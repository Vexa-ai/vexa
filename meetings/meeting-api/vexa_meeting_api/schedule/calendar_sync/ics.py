"""Reads a calendar feed into the meetings to plan: one per event, its next occurrence, with the link to join by."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Optional

from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens
from vexa_meeting_api.meeting.record.meeting_link import find_meeting_link, find_meeting_links
from vexa_meeting_api.schedule.calendar_sync.ics_snapshot import component_metadata
from vexa_meeting_api.schedule.calendar_sync.occurrences import (
    DEFAULT_HORIZON_DAYS, DEFAULT_LOOKBACK_S, as_utc, next_occurrence,
)


def _event_text(comp, key: str) -> str:
    v = comp.get(key)
    return str(v) if v is not None else ""


def _attendees(comp) -> list[dict]:
    """The event's human attendees — ``[{email, name?, partstat?}]`` from ATTENDEE lines.
    Rooms/resources (CUTYPE=RESOURCE|ROOM) are dropped; emails lowercase (they are the stable
    identity key for people-sets and kg person entities — NEVER an audience to contact)."""
    props = comp.get("ATTENDEE")
    out: list[dict] = []
    seen: set[str] = set()
    for a in (props if isinstance(props, list) else [props] if props is not None else []):
        params = getattr(a, "params", {}) or {}
        if str(params.get("CUTYPE", "INDIVIDUAL")).upper() in ("RESOURCE", "ROOM"):
            continue
        email = str(a).strip()
        if email.lower().startswith("mailto:"):
            email = email[7:].strip()
        email = email.lower()
        if "@" not in email or email in seen:
            continue
        seen.add(email)
        entry: dict = {"email": email}
        cn = str(params.get("CN", "")).strip()
        if cn and cn.lower() != email:
            entry["name"] = cn
        partstat = str(params.get("PARTSTAT", "")).strip()
        if partstat:
            entry["partstat"] = partstat.lower()
        out.append(entry)
    return out


# The event properties the joinable link is read from, first hit wins: the conference property
# Google Calendar stamps on an event, the organiser's own LOCATION, then the DESCRIPTION text.
_LINK_SOURCES = ("X-GOOGLE-CONFERENCE", "LOCATION", "DESCRIPTION")

# Google Calendar adds a Meet conference to every event it creates unless the organiser removes it,
# so on an event that also carries one of these links the Meet conference is not where the meeting
# is. These links win, and are read from the iCalendar URL property too.
_OVERRIDING_PLATFORMS = frozenset({"telemost"})

_OVERRIDING_SOURCES = ("LOCATION", "URL", "DESCRIPTION")


def _pick_meeting_link(comp) -> Optional[tuple[str, str, str]]:
    """The link that names the room → ``(platform, native_meeting_id, url)`` or ``None``.

    A link the organiser had to type in themselves (``_OVERRIDING_PLATFORMS``) wins over anything
    else on the event; otherwise it is the first recognizable link of ``_LINK_SOURCES``."""
    for key in _OVERRIDING_SOURCES:
        for link in find_meeting_links(_event_text(comp, key)):
            if link[0] in _OVERRIDING_PLATFORMS:
                return link
    for key in _LINK_SOURCES:
        link = find_meeting_link(_event_text(comp, key))
        if link:
            return link
    return None


def parse_ics(text: str, *, now: datetime,
              horizon_days: int = DEFAULT_HORIZON_DAYS,
              lookback_s: float = DEFAULT_LOOKBACK_S,
              redact_values: tuple[str, ...] = (),
              changeover: Optional[tuple] = None) -> dict:
    """Parse an ICS feed → ``{"events": [PlannedEvent], "cancelled_uids": [uid]}``.

    PlannedEvent = ``{uid, title, scheduled_at, platform, native_meeting_id, meeting_url}`` —
    ONE per UID (the next upcoming occurrence). Events WITHOUT a recognizable meeting link
    still import — their ``platform``/``native_meeting_id``/``meeting_url`` are ``None`` and
    ``sync_user`` creates them as link-less planned rows (fail loud, never a silent skip).
    Cancelled events surface as ``cancelled_uids`` so ``sync_user`` can retire their rows.

    ``changeover``: the deployment moves from stepping series in UTC to the event's own timezone
    (``local_time_changeover``). An event then carries the other time its occurrence may have been planned
    at as ``also_at``. The result carries ``since``, the start of the window, and ``quiet_uids``, the series
    that are in the calendar with no date in the window: the other reading may have one."""
    from icalendar import Calendar

    window_start = now - timedelta(seconds=lookback_s)
    window_end = now + timedelta(days=horizon_days)
    events: list[dict] = []
    cancelled: list[str] = []
    quiet: list[str] = []

    # Group VEVENTs by UID FIRST: a recurring series arrives as one RRULE master plus any number
    # of RECURRENCE-ID override instances sharing the UID, in ARBITRARY feed order. The next
    # occurrence must be resolved across the WHOLE group — first-component-wins silently dropped
    # a series whenever a past override happened to precede its master in the walk (observed live:
    # one customer's bi-weekly vanished while its siblings imported fine).
    cal = Calendar.from_ical(text)
    calendar_metadata = component_metadata(
        cal, include_components=False, redact_values=redact_values,
    )
    groups: dict[str, list] = {}
    order: list[str] = []
    for comp in cal.walk("VEVENT"):
        uid = _event_text(comp, "UID").strip()
        if not uid:
            continue
        if uid not in groups:
            groups[uid] = []
            order.append(uid)
        groups[uid].append(comp)

    for uid in order:
        comps = groups[uid]
        master = next((c for c in comps if c.get("RECURRENCE-ID") is None), None)
        overrides = [c for c in comps if c.get("RECURRENCE-ID") is not None]
        is_cancelled = lambda c: _event_text(c, "STATUS").upper() == "CANCELLED"  # noqa: E731

        # the SERIES is cancelled only when its master is (or when there IS no master and every
        # override is) — a single cancelled occurrence must never retire the whole series row
        if (master is not None and is_cancelled(master)) or (master is None and comps and all(map(is_cancelled, comps))):
            cancelled.append(uid)
            continue

        # instances claimed by overrides never come from the master's expansion (moved OR cancelled)
        override_marks: set[datetime] = set()
        for c in overrides:
            rid = as_utc(c.get("RECURRENCE-ID") and c.get("RECURRENCE-ID").dt)
            if rid:
                override_marks.add(rid)

        candidates: list[tuple[datetime, Any, Optional[datetime]]] = []
        if master is not None:
            occ, other = next_occurrence(master, window_start=window_start, window_end=window_end,
                                          skip=override_marks, changeover=changeover)
            if occ is not None:
                candidates.append((occ, master, other))
        for c in overrides:
            if is_cancelled(c):
                continue
            dt = as_utc(c.get("DTSTART") and c.get("DTSTART").dt)
            if dt is not None and window_start <= dt <= window_end:
                candidates.append((dt, c, None))   # a moved date has the time it was moved to
        if not candidates:
            if master is not None and master.get("RRULE"):
                quiet.append(uid)
            continue
        occurrence, comp, also_at = min(candidates, key=lambda t: t[0])

        link = _pick_meeting_link(comp)
        # no recognizable link → import LINK-LESS (fail loud; the terminal shows "no link")
        platform, native_id, url = link if link else (None, None, None)
        # the joinable link is stored and handed to the bot, which joins as a guest: a host-only
        # token (`zak`) on it would be stored for nothing and echoed by everything that reads it
        url = strip_host_tokens(url) if url else url
        event_metadata = {
            "resolved_start": occurrence.isoformat(),
            "calendar": calendar_metadata,
            "component": component_metadata(comp, redact_values=redact_values),
        }
        if master is not None and comp is not master:
            event_metadata["series_master"] = component_metadata(
                master, redact_values=redact_values,
            )
        events.append({
            "uid": uid,
            "title": _event_text(comp, "SUMMARY").strip() or None,
            "scheduled_at": occurrence.isoformat(),
            "platform": platform,
            "native_meeting_id": native_id,
            "meeting_url": url,
            "attendees": _attendees(comp),
            "metadata": event_metadata,
            **({"also_at": also_at.isoformat()} if also_at else {}),
        })
    return {"events": events, "cancelled_uids": cancelled,
            **({"quiet_uids": quiet, "since": window_start.isoformat()} if changeover else {})}
