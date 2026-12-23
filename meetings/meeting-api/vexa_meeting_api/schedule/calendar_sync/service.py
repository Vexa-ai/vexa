"""Pure calendar-sync logic — ICS text → PlannedEvents → planned-meeting upserts.

Offline-testable: ``parse_ics`` is a pure function over the feed text + a clock; ``sync_user``
drives the injected TranscriptStore's planned-meeting primitives (the SAME ones POST /meetings
uses, so every insert takes the per-user advisory lock and respects the unique partial index).

The load-bearing rule: **one row per calendar UID — the NEXT upcoming occurrence only.** A weekly
meeting reuses the same Meet link every occurrence; two scheduled rows on one native id would
violate the active-row unique index. Importing only the next occurrence sidesteps that entirely
(the following occurrence imports on a later sweep, after the current one completes).

Import rule (fail loud, design-spec meeting-lifecycle-v2 §v4 BUG-2): EVERY upcoming event
imports. Events with a RECOGNIZABLE meeting link (Meet/Zoom/Teams via ``collector.meeting_link``)
import armed; events WITHOUT one import as LINK-LESS planned rows (``platform='unknown'``,
no native id) so the terminal can render the honest "bot not armed — no link" state instead of
the event silently vanishing. A link appearing in a later feed sweep arms the existing row.
``STATUS:CANCELLED`` events and UIDs that vanish from the feed cancel their still-planned row;
a row the bot FSM owns (live/completed) is NEVER touched by sync.

Two DIFFERENT events on one link (a standing room reused by a second invite) cannot both hold it:
the active-row index allows one row per link. The armed event that starts first holds it; the other
keeps a LINK-LESS row marked ``auto_join_waiting``, and takes the link on the sweep after the holder
is over (``_ranks_before``, ``claim_link``).

Adoption by link is by (platform, native) over EVERY non-terminal row, intent AND live. An
imported event whose meeting is already running attaches its calendar identity to that live row
(``_attach_live_source`` — uid/sources only, never ``auto_join``/``scheduled_at``/status) rather
than importing a sibling: a sibling is what the auto-join sweep sends a SECOND bot for.

TERMINAL rows are past and are never matched or adopted — but they are not weightless, and WHICH
terminal a row reached decides opposite things about whether its occurrence still wants a bot. That
decision is not made here: ``lifecycle.occurrence.disposition`` owns the whole table (USER_STOPPED /
SERVED / RETRY over every status × completion_reason the codebase can emit), and this module asks it.

A **RETRY** occurrence is unserved — the bot never reached the room. When the auto-join sweep
dispatched for one (``data.auto_join_last_attempt``) and its bot then failed to join, the row goes
terminal, leaves this module's index, and the very next sweep of the same feed finds an unmatched UID
and creates a sibling that is due on sight — a fresh bot every sync interval until the grace window
closes (live 2026-08-17). So the replacement row CARRIES that spent attempt forward
(``_spent_attempt``), scoped to the OCCURRENCE and not the UID: a weekly meeting whose bot failed
today still sends one tomorrow. The attempt stamps belong to that occurrence, so a row sync moves to
another occurrence drops them (``_attempt_reset``).

A **SERVED** or **USER_STOPPED** occurrence is finished, and recreating it hands the sweep a row to
send a second bot on. That is exactly what happened on one deployment: meeting 90007 was deliberately
stopped at 22:28:31, sync recreated the occurrence as 90008 at 22:28:46, and the sweep — its 300s
backoff since 22:21:01 legitimately elapsed — dispatched a fresh bot at 22:28:47, into the
meeting, uninvited. So a finished occurrence is NOT recreated (``_finished_row``): it is already in
the user's list as the terminal meeting that carries its transcript, which is a truer record than an
empty planned sibling, and no row means nothing for the sweep to arm. Occurrence-scoped like the
backoff (``OCCURRENCE_MATCH_S``), so next week's instance imports armed. Nor does a finished
occurrence take over another plan, whether of its own series or on the same link: the series' plan for
a later date stays where it is, and one left at the finished occurrence or before it is retired like a
cancelled event's, unless the user switched its bot off or made it for that very occurrence
(``_follows_a_finished``).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from itertools import takewhile
from typing import Any, Iterable, Optional

from vexa_meeting_api.meeting.record.meeting_link import find_meeting_link, find_meeting_links
from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens, strip_host_tokens_in
from vexa_meeting_api.bots.lifecycle import may_dispatch_again
from vexa_meeting_api.doors.outbound.stored_text import safe_text
from vexa_meeting_api.schedule.calendar_sync.changeover import TwoReadings

# How far ahead the importer looks (events beyond it import on a later sweep) and how far back a
# started occurrence still counts as "next" (keeps a due row alive while the auto-join grace runs).
DEFAULT_HORIZON_DAYS = 14
DEFAULT_LOOKBACK_S = 900

# How close two ``scheduled_at`` values must be to be the SAME occurrence of a UID. A feed nudging
# a start by a few seconds between sweeps is the same occurrence; the next occurrence of any real
# recurrence is minutes-to-days away, never inside this. Deliberately far below the shortest
# plausible recurrence interval — the suppression this scopes must NEVER reach tomorrow's meeting.
OCCURRENCE_MATCH_S = 300

_INTENT = ("idle", "scheduled")
_TERMINAL = ("completed", "failed")


def _as_utc(value: Any) -> Optional[datetime]:
    """An icalendar DTSTART (datetime or all-day date) → tz-aware UTC datetime."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime.combine(value, time(0, 0), tzinfo=timezone.utc)
    return None


def _event_text(comp, key: str) -> str:
    v = comp.get(key)
    return str(v) if v is not None else ""


def _next_occurrence(comp, *, window_start: datetime, window_end: datetime, skip: Optional[set] = None,
                     changeover: Optional[tuple] = None) -> tuple[Optional[datetime], Optional[datetime]]:
    """The event's next occurrence inside the window — DTSTART for a one-off, RRULE-expanded
    (EXDATE-respecting) for a recurring event. ``None`` when nothing falls in the window.
    ``skip`` = occurrence datetimes claimed by RECURRENCE-ID override components — those
    instances belong to the overrides, never to the master's expansion.

    With it the other time the occurrence may have been planned at, while a deployment changes over
    (``TwoReadings``)."""
    raw_dtstart = comp.get("DTSTART") and comp.get("DTSTART").dt
    dtstart = _as_utc(raw_dtstart)
    if dtstart is None:
        return None, None
    rrule_prop = comp.get("RRULE")
    if not rrule_prop:
        return (dtstart if window_start <= dtstart <= window_end else None), None

    from dateutil.rrule import rrulestr

    # Expand in the event's OWN timezone, never in UTC. A recurrence is a WALL-CLOCK rule
    # ("every Wednesday at 15:00 in Madrid"), so stepping a UTC-normalised DTSTART pins every
    # instance to the offset the series happened to start with: a rule created in winter fires
    # an hour late all summer, and one created in summer fires an hour early all winter. The
    # seed keeps its tzinfo and each occurrence is converted below, where the offset is
    # recomputed per instance. This also keeps EXDATE comparable: exclusions carry their own
    # correct offset, so a mismatched expansion silently resurrects cancelled instances.
    seed = raw_dtstart if isinstance(raw_dtstart, datetime) and raw_dtstart.tzinfo else dtstart
    rule_text = rrule_prop.to_ical().decode()
    try:
        rule = rrulestr(rule_text, dtstart=seed)
    except (ValueError, TypeError):
        return None, None
    exdates: set[datetime] = set(skip or ())
    ex_prop = comp.get("EXDATE")
    for ex in (ex_prop if isinstance(ex_prop, list) else [ex_prop] if ex_prop else []):
        for d in getattr(ex, "dts", []):
            ex_utc = _as_utc(d.dt)
            if ex_utc:
                exdates.add(ex_utc)
    if changeover:
        dates = TwoReadings(rule_text, seed).dates(window_start, window_end, changeover)
    else:
        own = map(_as_utc, rule.xafter(window_start, inc=True))
        dates = ((at, None) for at in takewhile(lambda at: at <= window_end, own))
    return next((call for call in dates if call[0] not in exdates), (None, None))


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


def _ical_text(value: Any, redact_values: tuple[str, ...] = ()) -> str:
    """One iCalendar value/parameter as lossless-enough UTF-8 JSON text."""
    encoded = value.to_ical() if hasattr(value, "to_ical") else value
    text = encoded.decode("utf-8", errors="replace") if isinstance(encoded, bytes) else str(encoded)
    for secret in redact_values:
        if secret:
            text = text.replace(secret, "[REDACTED_FEED_URL]")
    # A host's own calendar carries Zoom START links (`?zak=`, the host token); the snapshot is
    # stored, so the token is dropped from every URL in it.
    return strip_host_tokens_in(text)


def _component_metadata(comp, *, include_components: bool = True,
                        redact_values: tuple[str, ...] = ()) -> dict:
    """JSON-safe snapshot of every property + parameter on one iCalendar component.

    Values stay in their canonical iCalendar representation so timezone identifiers, recurrence
    rules, custom X-properties, attendee parameters, and provider extensions survive without a
    provider-specific schema. Repeated properties remain ordered arrays.

    ``recursive=False`` is load-bearing: icalendar's ``property_items`` defaults to walking the
    component's DESCENDANTS as well, so the flat property map for one VEVENT absorbed every OTHER
    VEVENT's UID/SUMMARY/DESCRIPTION/ATTENDEE/LOCATION when called on the Calendar, and every
    VALARM's when called on an event (measured live 2026-08-17: four UIDs inside one event's
    snapshot — a cross-event property bleed AND O(N²) stored bytes). Child components still ride
    along, in their own ``components`` entries, via the explicit ``subcomponents`` walk below.
    """
    properties: dict[str, list[dict]] = {}
    for raw_name, value in comp.property_items(recursive=False):
        name = str(raw_name).upper()
        if name in ("BEGIN", "END"):
            continue
        entry: dict = {"value": _ical_text(value, redact_values)}
        params = getattr(value, "params", None)
        if params:
            entry["parameters"] = {
                str(key).upper(): [_ical_text(item, redact_values) for item in param]
                if isinstance(param, (list, tuple)) else _ical_text(param, redact_values)
                for key, param in params.items()
            }
        properties.setdefault(name, []).append(entry)
    snapshot: dict = {"name": str(getattr(comp, "name", "")).upper(),
                      "properties": properties}
    if include_components:
        children = [_component_metadata(child, redact_values=redact_values)
                    for child in getattr(comp, "subcomponents", [])]
        if children:
            snapshot["components"] = children
    return snapshot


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
    calendar_metadata = _component_metadata(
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
            rid = _as_utc(c.get("RECURRENCE-ID") and c.get("RECURRENCE-ID").dt)
            if rid:
                override_marks.add(rid)

        candidates: list[tuple[datetime, Any, Optional[datetime]]] = []
        if master is not None:
            occ, other = _next_occurrence(master, window_start=window_start, window_end=window_end,
                                          skip=override_marks, changeover=changeover)
            if occ is not None:
                candidates.append((occ, master, other))
        for c in overrides:
            if is_cancelled(c):
                continue
            dt = _as_utc(c.get("DTSTART") and c.get("DTSTART").dt)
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
            "component": _component_metadata(comp, redact_values=redact_values),
        }
        if master is not None and comp is not master:
            event_metadata["series_master"] = _component_metadata(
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


def _calendar_sources(data: dict) -> list[dict]:
    raw = data.get("calendar_sources")
    return [dict(source) for source in raw if isinstance(source, dict) and source.get("id")] \
        if isinstance(raw, list) else []


def _source_entry(calendar_id: str, calendar_name: Optional[str], uid: str,
                  auto_join: bool, *, bot_name: Optional[str] = None,
                  metadata: Optional[dict] = None) -> dict:
    source = {"id": calendar_id, "name": calendar_name or "Calendar", "uid": uid,
              "auto_join": bool(auto_join), "bot_name": bot_name or "Vexa"}
    if metadata:
        source["event"] = metadata
    return source


def _auto_join_user_set(data: dict) -> bool:
    """Has the USER pinned this row's auto-join with a PATCH? Their choice outranks the feed."""
    return bool(data.get("auto_join_user_set"))


def _switched_off(data: dict) -> bool:
    """Did the person say, on this row, that they want no bot there?"""
    return _auto_join_user_set(data) and not data.get("auto_join", True)


def _over(row: dict) -> bool:
    """Is this terminal row's occurrence not to be planned again? The bot was there, or the user stopped it
    (``lifecycle.occurrence``) or had switched it off on this row: a new row would be armed by the
    calendar's default."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return not may_dispatch_again(row) or _switched_off(data)


def _source_updates(sources: list[dict], *, user_set: bool = False) -> dict:
    """The row patch that mirrors ``sources`` — the plural authority plus the singular fields
    old clients still read. ``auto_join`` is DERIVED from the connected calendars' policy, so it
    is omitted once the user has set it per-meeting (``user_set``): a sweep must never re-arm a
    meeting the user disarmed."""
    primary = sources[0] if sources else None
    updates = {
        "calendar_sources": sources or None,
        "calendar_uid": primary.get("uid") if primary else None,
        "calendar_connection_id": primary.get("id") if primary else None,
        "calendar_name": primary.get("name") if primary else None,
    }
    if not user_set:
        updates["auto_join"] = any(
            bool(source.get("auto_join", True)) for source in sources
        )
    return updates


def _replace_source(sources: list[dict], source: dict) -> list[dict]:
    replaced = False
    out = []
    for item in sources:
        if item.get("id") == source["id"]:
            out.append(source)
            replaced = True
        else:
            out.append(item)
    if not replaced:
        out.append(source)
    return out


async def _attach_live_source(store, user_id: int, row: dict, ev: dict, *,
                              calendar_id: Optional[str], calendar_name: Optional[str],
                              bot_name: Optional[str], auto_join_default: bool):
    """Attach this calendar's source to a row the bot FSM already owns — IDENTITY ONLY.

    An event whose meeting is ALREADY LIVE (the user sent a bot by hand, or an earlier occurrence
    is still running) must not import as a sibling row: the auto-join sweep would then dispatch a
    SECOND bot into the same room at the scheduled start (observed live 2026-08-17 — rows
    90001 live + 90002 imported, one native ``mmm-nnnn-ppp``, two bots).

    Only the calendar identity keys are merged (``calendar_uid`` + ``calendar_sources`` and the
    singular mirrors). ``auto_join``, ``auto_join_user_set``, ``calendar_managed``, ``scheduled_at``
    and ``status`` are NEVER written here: adopting a live row must never re-arm it, and the row's
    auto-join marker belongs to the user's own PATCH.
    """
    attach = getattr(store, "attach_calendar_source", None)
    if attach is None:
        return None
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    sources: Optional[list[dict]]
    if calendar_id:
        source = _source_entry(
            calendar_id, calendar_name, ev["uid"], auto_join_default,
            bot_name=bot_name, metadata=ev.get("metadata"),
        )
        existing = _calendar_sources(data)
        sources = _replace_source(existing, source)
        if sources == existing and data.get("calendar_uid") == ev["uid"]:
            return None
    else:
        # legacy singular feed: never steal a row another UID already stamped
        if data.get("calendar_uid"):
            return None
        sources = None
    return await attach(user_id, row["id"], calendar_uid=ev["uid"], calendar_sources=sources)


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _same_occurrence(left: Any, right: Any) -> bool:
    """Do two ISO ``scheduled_at`` values name the same occurrence (within OCCURRENCE_MATCH_S)?"""
    a, b = _as_utc(_parse_iso(left)), _as_utc(_parse_iso(right))
    if a is None or b is None:
        return False
    return abs((a - b).total_seconds()) <= OCCURRENCE_MATCH_S


# What the auto-join sweep stamps about ONE occurrence: the refusal, the dispatch attempt, the backoff.
_ATTEMPT_KEYS = ("auto_join_error", "auto_join_last_attempt", "auto_join_next_retry")


def _attempt_reset(data: dict, scheduled_at: Any) -> dict:
    """The ``update_planned_meeting`` patch that drops a row's auto-join attempt stamps when sync
    moves it to ANOTHER occurrence. A nudge inside ``OCCURRENCE_MATCH_S`` is the same occurrence and
    keeps them — the backoff is still owed. All three keys go, not only those in ``data``: the sweep
    may stamp the row between this tick's read and the store's locked write."""
    if _same_occurrence(data.get("scheduled_at"), scheduled_at):
        return {}
    return dict.fromkeys(_ATTEMPT_KEYS)


def _is_of(row: dict, ev: dict) -> bool:
    """Is the row's date the event's occurrence? While a deployment changes over, at either of the
    occurrence's times (``also_at``)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    return any(_same_occurrence(data.get("scheduled_at"), ev.get(key)) for key in ("scheduled_at", "also_at"))


def _finished_row(rows: Iterable[dict], ev: dict) -> Optional[dict]:
    """The one of a UID's finished rows that FINISHED this event's occurrence, or ``None``.

    Finished means ``lifecycle.occurrence`` classed the row SERVED (the bot reached the room and the
    visit is over) or USER_STOPPED (the user said no). Either way the occurrence must not be
    recreated: the recreated row is what the auto-join sweep dispatches a SECOND bot on once the
    backoff elapses (90007 completed/stopped 22:28:31 → 90008 recreated 22:28:46 →
    bot dispatched 22:28:47, uninvited, into a meeting its owner had ended).

    An occurrence whose bot the user had switched off on its row is finished too, however the run ended.

    Deliberately NOT gated on ``auto_join_last_attempt`` the way ``_spent_attempt`` is. The backoff
    needs positive evidence of a dispatch because it is a rate limit on retries; this is not a retry
    rule but an eligibility rule, and an occurrence the user botted BY HAND and then stopped is as
    finished as one the sweep dispatched.

    Occurrence-scoped (``OCCURRENCE_MATCH_S``), never UID-scoped: today's weekly standup being
    finished says nothing about next week's, which imports armed. A plan can end ahead of its time (the
    user cancels it), also while an earlier one is still to come, so every finished row counts.
    """
    return next((row for row in rows if _is_of(row, ev)), None)


def _follows_a_finished(row: dict, ev: dict) -> bool:
    """Does the series' planned row follow the feed to the event's occurrence, which is FINISHED? Only where that
    sends no uninvited bot: the user switched the row off, or it is their own plan for this very occurrence (they
    planned it again, or set the bot to join on this row)."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    theirs = _auto_join_user_set(data) or not data.get("calendar_managed")
    return _switched_off(data) or (theirs and _is_of(row, ev))


def _is_later(row: dict, ev: dict) -> bool:
    """Is the row the plan of a later date than the event's occurrence? When it is not, and that occurrence is the
    next one, the row is a second plan for it or of a date the series does not have."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    at = _as_utc(_parse_iso(data.get("scheduled_at")))
    return not _is_of(row, ev) and (at is None or at > _as_utc(_parse_iso(ev["scheduled_at"])))


def _spent_attempt(row: dict, ev: dict) -> Optional[dict]:
    """The auto-join backoff a FAILED row leaves owed to a re-import of the SAME occurrence.

    ``None`` when nothing is owed. A ``failed`` row that carries ``auto_join_last_attempt`` is a row
    the auto-join sweep dispatched a bot for; if the bot then failed to join, the row went terminal
    and dropped out of both the sweep's predicate and this module's ``by_uid`` index — so the very
    next sync saw an unmatched UID and created a sibling, which was due on sight. The result was a
    fresh bot every sync interval until the grace window expired (live 2026-08-17:
    90003 failed 20:06:25 → 90004 created 20:06:35 → dispatched 20:06:42).

    The fix is to carry the attempt forward, not to suppress the import: the row still appears, the
    terminal still renders it, and it re-arms once the backoff the sweep owns has elapsed.

    Scoped to the OCCURRENCE, never to the UID: a weekly meeting whose bot failed today must still
    send one tomorrow. Same UID + a ``scheduled_at`` outside ``OCCURRENCE_MATCH_S`` is a different
    occurrence and owes nothing.
    """
    if not may_dispatch_again(row) or row.get("status") not in _TERMINAL:
        return None
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    attempted_at = data.get("auto_join_last_attempt")
    if not isinstance(attempted_at, str) or not attempted_at:
        return None  # positive evidence only — a row nothing auto-dispatched owes no backoff
    if not _same_occurrence(data.get("scheduled_at"), ev.get("scheduled_at")):
        return None
    error = safe_text(data.get("auto_join_error"))
    if not isinstance(error, str) or not error:
        # The sweep's spawn SUCCEEDED and the bot failed later, so no spawn-side error was ever
        # stamped. Say the true thing rather than nothing (P18) — this row is not firing yet, and
        # the terminal has to be able to tell the user why.
        error = (f"the previous auto-join for this occurrence ended '{row.get('status')}' "
                 f"(meeting {row.get('id')}) — waiting out the auto-join backoff before retrying")
    return {"auto_join_last_attempt": attempted_at, "auto_join_error": error}


def _remember(rows: list, row: dict) -> None:
    """Fold a created/updated row back into the caller's row list — the sweep reads a user's rows
    ONCE per tick and drives every one of their connections off that one list."""
    for index, existing in enumerate(rows):
        if existing.get("id") == row.get("id"):
            rows[index] = row
            return
    rows.append(row)


def _forget(rows: list, meeting_id) -> None:
    rows[:] = [row for row in rows if row.get("id") != meeting_id]


def _is_managed(data: dict) -> bool:
    """Did a calendar CREATE this row? Rows of the singular pre-plural feed carry only
    ``calendar_uid`` — no sources, no marker — and are the calendar's all the same."""
    return bool(data.get(
        "calendar_managed", bool(_calendar_sources(data)) or bool(data.get("calendar_uid")),
    ))


def _is_other_event(row: dict, ev: dict, calendar_id: Optional[str]) -> bool:
    """Does this row, holding ``ev``'s link, stand for a DIFFERENT calendar event?

    Within one calendar the UID decides. Across calendars one meeting may be listed under two UIDs,
    so another calendar's row is another event only when it is also at another time. A row with no
    calendar identity (planned or started by hand) is never another event: it is adopted."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    sources = _calendar_sources(data)
    mine = next((s for s in sources if s.get("id") == calendar_id), None) if calendar_id else None
    if mine is not None:
        return mine.get("uid") != ev["uid"]
    uids = [s.get("uid") for s in sources] or [data.get("calendar_uid")]
    if not any(uids) or ev["uid"] in uids:
        return False
    return not calendar_id or not _same_occurrence(data.get("scheduled_at"), ev["scheduled_at"])


def _ranks_before(auto_join: bool, when: Any, other_auto_join: bool, other_when: Any) -> bool:
    """Which of two planned events holds the link they share: the one a bot is due for, then the
    earlier one. A tie leaves the link where it is."""
    if auto_join != other_auto_join:
        return auto_join
    a, b = _as_utc(_parse_iso(when)), _as_utc(_parse_iso(other_when))
    return a is not None and (b is None or a < b)


#: What the row without the link carries. Everyone who may read that row reads this, and they need not
#: be allowed to see the event that holds the link, so it says nothing about which one it is.
LINK_IN_USE = {
    "code": "link_in_use",
    "message": "Another planned meeting has the same link. This one gets it when that one is over.",
}


async def sync_user(store, user_id: int, parsed: dict, *, auto_join_default: bool = True,
                    calendar_id: Optional[str] = None,
                    calendar_name: Optional[str] = None,
                    bot_name: Optional[str] = None,
                    legacy: bool = False,
                    rows: Optional[list] = None,
                    writable_workspaces: "Optional[set[str]]" = None) -> dict:
    """Upsert one user's parsed feed against their meeting rows. Returns
    ``{"created": [...], "updated": [...], "cancelled": [...], counts...}`` where each list entry
    is ``{id, native, status, when}`` for the caller to fan out as WS frames.

    Rules: a legacy row is matched by ``data.calendar_uid``; plural feeds match the tuple
    ``(calendar connection id, UID)`` carried in ``data.calendar_sources``. An INTENT-status row follows the feed
    (time/title/link moves, cancellation); a row the bot FSM owns is NEVER touched; a feed event
    colliding with a MANUALLY planned row for the same (platform, native) ADOPTS that row (stamps
    the uid) instead of duplicating it.

    ``legacy`` marks the ONE connection that inherited the singular pre-plural feed: only its
    sweep claims rows carrying a bare ``calendar_uid``, so a second calendar never cancels them.
    ``rows`` (optional) lets the caller supply the user's rows — read once per tick and shared
    across that user's connections; this pass keeps the list current as it writes."""
    if rows is None:
        rows = await store.list_meetings(user_id)
    by_uid: dict[str, dict] = {}
    by_native: dict[tuple, dict] = {}
    # FAILED rows the auto-join sweep already dispatched for, newest attempt per UID. Not an
    # adoption index — a terminal row is never adopted — but the carrier of the retry backoff a
    # spent attempt owes, so recreating the row cannot re-arm it instantly (see _spent_attempt).
    terminal_attempts: dict[str, dict] = {}
    # FINISHED rows per UID (served, or user-stopped). A finished occurrence is never recreated as
    # a dispatchable row (see _finished_row). Kept separate from the backoff index because the two
    # dispositions decide opposite things.
    finished_rows: dict[str, list[dict]] = {}
    # Series workspace map (prep-v3 slice a): a NEW occurrence of a known calendar UID inherits
    # the workspace of the series' newest row that carries one — recurring meetings keep their
    # room without asking. An explicit unbind writes `workspace_unbound` on the row, which the
    # newest-wins scan respects as a tombstone (inheritance stops until the user binds again).
    series_ws: dict[str, Optional[str]] = {}
    series_stamp: dict[str, str] = {}
    for row in rows:
        if row.get("shared"):
            continue  # another user's meeting mounted in — never a series/identity source here
        data = row.get("data") if isinstance(row.get("data"), dict) else {}
        sources = _calendar_sources(data)
        source = next((item for item in sources if item.get("id") == calendar_id), None) \
            if calendar_id else None
        # Existing single-feed rows predate calendar_sources; the LEGACY connection's sweep (the
        # one that inherited the singular feed) adopts them by UID and stamps them. Every other
        # connection ignores them — an unstamped row is not evidence that THIS calendar dropped
        # the event. Once stamped, every later match is scoped by connection id.
        uid = source.get("uid") if source else (
            data.get("calendar_uid") if not sources and (not calendar_id or legacy) else None
        )
        if uid and (data.get("workspace_id") or data.get("workspace_unbound")):
            stamp = str(row.get("start_time") or data.get("scheduled_at") or "")
            if uid not in series_stamp or stamp >= series_stamp[uid]:
                series_stamp[uid] = stamp
                series_ws[uid] = None if data.get("workspace_unbound") else data.get("workspace_id")
        if row.get("status") in _TERMINAL:
            # A terminal row is past — it never matches, adopts, or gets touched. What it leaves
            # behind depends on how the run ENDED, and the two answers are opposites.
            if uid and _over(row):
                # FINISHED (served, or the user stopped it or wanted no bot). This occurrence must
                # never be recreated as a dispatchable row. The occurrence match happens where the
                # event is known, so a stale week's finished run never suppresses this week's.
                finished_rows.setdefault(uid, []).append(row)
            elif uid:
                # UNSERVED failure: a retry is owed, but if the sweep dispatched for it, the
                # backoff that dispatch earned is owed too, and the row about to replace it is the
                # only thing left to carry it. Keep the NEWEST attempt per UID.
                attempted_at = _as_utc(_parse_iso(data.get("auto_join_last_attempt")))
                if attempted_at is not None:
                    held = terminal_attempts.get(uid)
                    previous = _as_utc(_parse_iso(
                        (held.get("data") or {}).get("auto_join_last_attempt")
                    )) if held else None
                    if previous is None or previous <= attempted_at:
                        terminal_attempts[uid] = row
            continue
        if uid and uid not in by_uid:
            by_uid[uid] = row
        # The adoption index admits EVERY non-terminal row — intent (idle/scheduled) AND the FSM
        # statuses (requested/joining/awaiting_admission/active/needs_help/stopping). A live row is
        # still the meeting on that link, so an imported event attaches to it (identity only)
        # instead of creating a sibling; only completed/failed rows are past (their link may be
        # re-met, which is what the DB's partial unique index allows).
        if row.get("native_meeting_id"):
            by_native.setdefault((row["platform"], row["native_meeting_id"]), row)

    out = {"created": [], "updated": [], "cancelled": []}
    # The earliest first, so a link two events share goes to the next meeting on it.
    latest = datetime.max.replace(tzinfo=timezone.utc)
    events = sorted(parsed.get("events", []),
                    key=lambda ev: _as_utc(_parse_iso(ev["scheduled_at"])) or latest)
    finished_uids = {ev["uid"] for ev in events if _finished_row(finished_rows.get(ev["uid"], ()), ev)}
    # What a series' plan stands for: a finished occurrence says nothing about the plan of a later date.
    feed_times = {ev["uid"]: ev["scheduled_at"] for ev in events if ev["uid"] not in finished_uids}
    wanted: set = set()   # plans on a link that another event of this feed needs

    def index_link(row: dict) -> None:
        for key in [k for k, held in by_native.items() if held["id"] == row["id"]]:
            del by_native[key]
        if row.get("native_meeting_id"):
            by_native[(row["platform"], row["native_meeting_id"])] = row

    def record_update(row: dict) -> None:
        _remember(rows, row)
        out["updated"].append({"id": row["id"], "native": row.get("native_meeting_id"),
                               "status": row.get("status"),
                               "when": (row.get("data") or {}).get("scheduled_at")})

    async def claim_link(ev: dict, holder: dict, auto_join: bool) -> bool:
        """Take ``ev``'s link from the event holding it when ``ev`` ranks before it. True when the
        link is free for ``ev``; otherwise its row waits without one. Never taken from a row
        the bot FSM owns or one the user planned by hand."""
        held = holder.get("data") if isinstance(holder.get("data"), dict) else {}
        held_uid = next((s.get("uid") for s in _calendar_sources(held) if s.get("id") == calendar_id),
                        held.get("calendar_uid"))
        held_when = feed_times.get(held_uid) or held.get("scheduled_at")
        if (holder.get("status") in _INTENT and _is_managed(held)
                and _ranks_before(auto_join, ev["scheduled_at"],
                                  bool(held.get("auto_join", True)), held_when)):
            released = await store.update_planned_meeting(user_id, holder["id"], {
                "platform": "unknown", "native_meeting_id": None, "constructed_meeting_url": None,
                "auto_join_waiting": LINK_IN_USE,
            })
            if isinstance(released, dict) and not released.get("error"):
                index_link(released)
                for uid, known in by_uid.items():
                    if known["id"] == released["id"]:
                        by_uid[uid] = released
                record_update(released)
                return True
        wanted.add(holder["id"])
        return False

    for ev in events:
        link = (ev["platform"], ev["native_meeting_id"])
        row = by_uid.pop(ev["uid"], None)
        finished = ev["uid"] in finished_uids
        if row is not None:
            if row.get("status") not in _INTENT:
                continue  # the FSM owns it now — sync never fights a live/finished meeting
            data = row.get("data") if isinstance(row.get("data"), dict) else {}
            if finished and not _follows_a_finished(row, ev):
                if not _is_later(row, ev):
                    by_uid[ev["uid"]] = row  # a plan for nothing: retired below, like that of a cancelled event
                continue
            updates: dict = {}
            if calendar_id:
                sources = _calendar_sources(data)
                source = _source_entry(
                    calendar_id, calendar_name, ev["uid"], auto_join_default,
                    bot_name=bot_name, metadata=ev.get("metadata"),
                )
                next_sources = _replace_source(sources, source)
                if next_sources != sources:
                    updates.update(_source_updates(
                        next_sources, user_set=_auto_join_user_set(data),
                    ))
            if (data.get("title") or None) != ev["title"] and ev["title"]:
                updates["title"] = ev["title"]
            if data.get("scheduled_at") != ev["scheduled_at"]:
                updates["scheduled_at"] = ev["scheduled_at"]
                updates.update(_attempt_reset(data, ev["scheduled_at"]))
            # link updates only when the feed CARRIES a link — a link-less event never strips an
            # armed row's link (and never churns the row back to 'unknown' every sweep)
            if ev["platform"] and (row.get("native_meeting_id") != ev["native_meeting_id"] or row.get("platform") != ev["platform"]):
                holder = by_native.get(link) if ev["native_meeting_id"] else None
                if holder is None or await claim_link(ev, holder, bool(data.get("auto_join", True))):
                    updates["platform"] = ev["platform"]
                    updates["native_meeting_id"] = ev["native_meeting_id"]
                    updates["constructed_meeting_url"] = ev["meeting_url"]
                else:
                    if row.get("native_meeting_id"):
                        updates["platform"] = "unknown"
                        updates["native_meeting_id"] = None
                        updates["constructed_meeting_url"] = None
                    if data.get("auto_join_waiting") != LINK_IN_USE:
                        updates["auto_join_waiting"] = LINK_IN_USE
            elif data.get("auto_join_waiting"):
                updates["auto_join_waiting"] = None    # the event has no link any more
            # attendees follow the feed both ways — an invite list changes right up to the call
            if (data.get("attendees") or []) != (ev.get("attendees") or []):
                updates["attendees"] = ev.get("attendees") or []
            if not updates:
                continue
            updated = await store.update_planned_meeting(user_id, row["id"], updates)
            if isinstance(updated, dict) and not updated.get("error"):
                index_link(updated)
                record_update(updated)
            continue

        # no row for this uid — adopt a manual plan on the same link, else create
        # (a link-less event has no native identity to adopt by — always creates)
        manual = by_native.get(link) if ev["native_meeting_id"] else None
        if finished and manual is not None and manual.get("status") in _INTENT:
            continue  # that plan is for another date: moving it here would send a bot to a finished one
        shared_with = manual if manual is not None and _is_other_event(manual, ev, calendar_id) else None
        if manual is not None and shared_with is None:
            if manual.get("status") in _INTENT:
                wanted.add(manual["id"])
                manual_data = manual.get("data") or {}
                sources = _calendar_sources(manual_data)
                if calendar_id:
                    source = _source_entry(
                        calendar_id, calendar_name, ev["uid"], auto_join_default,
                        bot_name=bot_name, metadata=ev.get("metadata"),
                    )
                    next_sources = _replace_source(sources, source)
                    source_patch = _source_updates(
                        next_sources, user_set=_auto_join_user_set(manual_data),
                    )
                    source_patch["calendar_managed"] = bool(
                        manual_data.get("calendar_managed", False)
                    )
                else:
                    source_patch = {"calendar_uid": ev["uid"]}
                adopted = await store.update_planned_meeting(user_id, manual["id"], {
                    **source_patch,
                    "scheduled_at": ev["scheduled_at"],
                    **_attempt_reset(manual_data, ev["scheduled_at"]),
                })
                if isinstance(adopted, dict) and not adopted.get("error"):
                    by_uid_row = dict(adopted)
                    by_native[(ev["platform"], ev["native_meeting_id"])] = by_uid_row
                    _remember(rows, adopted)
                    out["updated"].append({"id": adopted["id"], "native": adopted.get("native_meeting_id"),
                                           "status": adopted.get("status"),
                                           "when": (adopted.get("data") or {}).get("scheduled_at")})
            else:
                # an FSM row on that link (live/joining/stopping) — it IS this event's meeting.
                # Stamp the calendar identity onto it so the terminal shows the link and the next
                # sweep matches it by UID; never create a sibling the auto-join sweep would send a
                # SECOND bot for, and never touch status / auto_join / scheduled_at.
                attached = await _attach_live_source(
                    store, user_id, manual, ev,
                    calendar_id=calendar_id, calendar_name=calendar_name,
                    bot_name=bot_name, auto_join_default=auto_join_default,
                )
                if isinstance(attached, dict) and not attached.get("error"):
                    by_native[(ev["platform"], ev["native_meeting_id"])] = attached
                    _remember(rows, attached)
                    out["updated"].append({"id": attached["id"],
                                           "native": attached.get("native_meeting_id"),
                                           "status": attached.get("status"),
                                           "when": (attached.get("data") or {}).get("scheduled_at")})
            continue  # never duplicate a row that already exists for this link

        # This occurrence is FINISHED — the bot came and the visit ended, or the user stopped it.
        # Recreating it hands the auto-join sweep something to dispatch on, which is how an
        # uninvited bot walked back into a meeting its owner had stopped 15 seconds earlier
        # (90007 → 90008). Nothing to create: the occurrence is already in the
        # user's list as the terminal meeting, carrying its transcript.
        if finished:
            continue

        waiting = shared_with is not None and not await claim_link(ev, shared_with, auto_join_default)
        if waiting:
            ev = {**ev, "platform": None, "native_meeting_id": None, "meeting_url": None}

        inherited_ws = series_ws.get(ev["uid"])  # None = no binding OR tombstoned — both mean "don't"
        # A NEW OCCURRENCE INHERITS THE SERIES' WORKSPACE ONLY WHILE ITS OWNER MAY STILL WRITE THERE.
        # Binding publishes the meeting to every member, which takes edit access on every
        # other path (`workspace_write`); a person demoted to viewer, or removed, since they bound
        # an earlier occurrence must not keep publishing future ones into it. Unknown (identity did
        # not answer, or no door is wired) is "may write nowhere": the occurrence is created
        # private, and the owner can bind it by hand.
        if inherited_ws and inherited_ws not in (writable_workspaces or set()):
            inherited_ws = None
        # A spent auto-join attempt on THIS occurrence rides onto the new row, so the sweep sees the
        # backoff it already earned instead of a virgin row that is due on sight.
        spent = _spent_attempt(terminal_attempts[ev["uid"]], ev) \
            if ev["uid"] in terminal_attempts else None
        created = await store.create_planned_meeting(
            user_id,
            platform=ev["platform"] or "unknown",   # link-less imports use the link-less-plan shape
            native_meeting_id=ev["native_meeting_id"],
            title=ev["title"],
            scheduled_at=ev["scheduled_at"],
            meeting_url=ev["meeting_url"],
            auto_join=auto_join_default,
            calendar_uid=ev["uid"],
            calendar_source=_source_entry(
                calendar_id, calendar_name, ev["uid"], auto_join_default,
                bot_name=bot_name, metadata=ev.get("metadata"),
            )
            if calendar_id else None,
            workspace_id=inherited_ws,
            workspace_source="series" if inherited_ws else None,
            attendees=ev.get("attendees") or None,
            auto_join_last_attempt=(spent or {}).get("auto_join_last_attempt"),
            auto_join_error=(spent or {}).get("auto_join_error"),
            auto_join_waiting=LINK_IN_USE if waiting else None,
        )
        if isinstance(created, dict) and not created.get("error"):
            index_link(created)
            _remember(rows, created)
            out["created"].append({"id": created["id"], "native": created.get("native_meeting_id"),
                                   "status": created.get("status"),
                                   "when": (created.get("data") or {}).get("scheduled_at")})

    # UIDs cancelled in the feed, or gone from it entirely — retire their STILL-PLANNED rows.
    cancelled_uids = set(parsed.get("cancelled_uids", [])) | set(by_uid.keys())
    quiet_uids = set(parsed.get("quiet_uids", []))
    for uid in cancelled_uids:
        row = by_uid.get(uid)
        if row is None:
            # explicitly-cancelled uid whose row was already consumed above (or never existed)
            continue
        if row.get("status") not in _INTENT:
            continue
        data = row.get("data") if isinstance(row.get("data"), dict) else {}
        if calendar_id:
            sources = _calendar_sources(data)
            remaining = [source for source in sources if source.get("id") != calendar_id]
            # A row the calendar CREATED is the calendar's to retire; one the user planned only
            # loses its calendar stamp.
            managed = _is_managed(data)
            if remaining or not managed:
                patch = _source_updates(
                    remaining, user_set=_auto_join_user_set(data),
                )
                if not remaining and not managed:
                    patch.pop("auto_join", None)
                updated = await store.update_planned_meeting(
                    user_id, row["id"], patch,
                )
                if isinstance(updated, dict) and not updated.get("error"):
                    _remember(rows, updated)
                    out["updated"].append({"id": updated["id"],
                                           "native": updated.get("native_meeting_id"),
                                           "status": updated.get("status"),
                                           "when": (updated.get("data") or {}).get("scheduled_at")})
                continue
        if uid in quiet_uids and _switched_off(data) and row["id"] not in wanted:
            # The other reading may have this date, and this row is all that remembers that the person
            # wants no bot for it. So it stays until its time is over.
            at = _as_utc(_parse_iso(data.get("scheduled_at")))
            if at is not None and at >= _as_utc(_parse_iso(parsed["since"])):
                continue
        deleted = await store.delete_planned_meeting(user_id, row["id"])
        if deleted:
            _forget(rows, row["id"])
            out["cancelled"].append({"id": row["id"], "native": row.get("native_meeting_id"),
                                     "status": "deleted", "when": None})

    out["counts"] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    return out
