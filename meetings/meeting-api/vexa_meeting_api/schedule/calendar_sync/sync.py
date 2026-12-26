"""Brings one person's planned meetings in line with their calendar.

The load-bearing rule: **one row per calendar UID — the NEXT upcoming occurrence only.** A weekly
meeting reuses the same Meet link every occurrence; two scheduled rows on one native id would
violate the active-row unique index. Importing only the next occurrence sidesteps that entirely
(the following occurrence imports on a later sweep, after the current one completes).

EVERY upcoming event
imports. Events with a RECOGNIZABLE meeting link (Meet/Zoom/Teams via ``meeting.record.meeting_link``)
import armed; events WITHOUT one import as LINK-LESS planned rows (``platform='unknown'``,
no native id) so the dashboard can render the honest "bot not armed — no link" state instead of
the event silently vanishing. A link appearing in a later feed sweep arms the existing row.
``STATUS:CANCELLED`` events and UIDs that vanish from the feed cancel their still-planned row;
a row the bot FSM owns (live/completed) is NEVER touched by sync.

Two DIFFERENT events on one link (a standing room reused by a second invite) cannot both hold it:
the active-row index allows one row per link. The armed event that starts first holds it; the other
keeps a LINK-LESS row marked ``auto_join_waiting``, and takes the link on the sweep after the holder
is over (``_ranks_before``, ``claim_link``). A meeting the user planned by hand for another time takes its
place in that line: an armed event before it gets the link, and the plan, its time unchanged, gets the link back
when that event is over (``return_links``). One planned for the event's own time, or for no time, is that
event's and is adopted.

Adoption by link is by (platform, native) over EVERY non-terminal row, intent AND live. An
imported event whose meeting is already running attaches its calendar identity to that live row
(``attach_live_source`` — uid/sources only, never ``auto_join``/``scheduled_at``/status) rather
than importing a sibling: a sibling is what the auto-join sweep sends a SECOND bot for.

TERMINAL rows are past and are never matched or adopted — but they are not weightless, and WHICH
terminal a row reached decides opposite things about whether its occurrence still wants a bot. That
decision is not made here: ``bots.lifecycle.occurrence.disposition`` owns the whole table (USER_STOPPED /
SERVED / RETRY over every status × completion_reason the codebase can emit), and this module asks it.

A **RETRY** occurrence is unserved — the bot never reached the room. When the auto-join sweep
dispatched for one (``data.auto_join_last_attempt``) and its bot then failed to join, the row goes
terminal, leaves this module's index, and the very next sweep of the same feed finds an unmatched UID
and creates a sibling that is due on sight — a fresh bot every sync interval until the grace window
closes. So the replacement row CARRIES that spent attempt forward
(``spent_attempt``), scoped to the OCCURRENCE and not the UID: a weekly meeting whose bot failed
today still sends one tomorrow. The attempt stamps belong to that occurrence, so a row sync moves to
another occurrence drops them (``attempt_reset``).

A **SERVED** or **USER_STOPPED** occurrence is finished, and recreating it hands the sweep a row to
send a second bot on: a meeting its owner stopped would be recreated seconds later, and once the
sweep's backoff had elapsed a fresh bot would walk in, uninvited. So a finished occurrence is NOT recreated (``finished_row``): it is already in
the user's list as the terminal meeting that carries its transcript, which is a truer record than an
empty planned sibling, and no row means nothing for the sweep to arm. Occurrence-scoped like the
backoff (``OCCURRENCE_MATCH_S``), so next week's instance imports armed. Nor does a finished
occurrence take over another plan, whether of its own series or on the same link: the series' plan for
a later date stays where it is, and one left at the finished occurrence or before it is retired like a
cancelled event's, unless the user switched its bot off or made it for that very occurrence
(``follows_a_finished``).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from vexa_meeting_api.meeting.retention.hold import PLAN_CONTENT, HoldRefusal
from vexa_meeting_api.schedule.calendar_sync.occurrences import as_utc, parse_iso
from vexa_meeting_api.schedule.calendar_sync.past_runs import (
    TERMINAL, attempt_reset, finished_row, follows_a_finished, is_later, is_over, spent_attempt,
)
from vexa_meeting_api.schedule.calendar_sync.sources import (
    at_the_users_time, attach_live_source, auto_join_user_set, calendar_sources, is_managed, is_other_event,
    outlives_its_event, replace_source, source_entry, source_updates, switched_off,
)

log = logging.getLogger(__name__)

_INTENT = ("idle", "scheduled")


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


def _ranks_before(auto_join: bool, when: Any, other_auto_join: bool, other_when: Any) -> bool:
    """Which of two planned events holds the link they share: the one a bot is due for, then the
    earlier one. A tie leaves the link where it is."""
    if auto_join != other_auto_join:
        return auto_join
    a, b = as_utc(parse_iso(when)), as_utc(parse_iso(other_when))
    return a is not None and (b is None or a < b)


#: What the row without the link carries. Everyone who may read that row reads this, and they need not
#: be allowed to see the event that holds the link, so it says nothing about which one it is.
LINK_IN_USE = {
    "code": "link_in_use",
    "message": "Another planned meeting has the same link. This one gets it when that one is over.",
}


def _waiting_with_link(row: dict) -> dict:
    """What a user's own plan carries while an event has its link. No feed says that link again, so the
    row remembers it; it is this meeting's own link, which its readers saw before."""
    data = row.get("data") or {}
    return {**LINK_IN_USE, "link": {"platform": row.get("platform"),
                                    "native_meeting_id": row.get("native_meeting_id"),
                                    "constructed_meeting_url": data.get("constructed_meeting_url")}}


def _waits(data: dict) -> bool:
    waiting = data.get("auto_join_waiting")
    return isinstance(waiting, dict) and waiting.get("code") == LINK_IN_USE["code"]


def _remembered(data: dict) -> dict:
    """The link a waiting plan gets back; empty for a calendar's own row, whose feed says it."""
    return (data["auto_join_waiting"].get("link") or {}) if _waits(data) else {}


async def _update_plan(store, user_id: int, meeting_id: int, updates: dict) -> Optional[dict]:
    """Bring a plan in line with its event. Under a legal hold its title and its people stay as they are, and the
    rest, its time and its link, still follows the calendar. None when that leaves nothing to write."""
    try:
        return await store.update_planned_meeting(user_id, meeting_id, updates)
    except HoldRefusal:
        allowed = {key: value for key, value in updates.items() if key not in PLAN_CONTENT}
        return await store.update_planned_meeting(user_id, meeting_id, allowed) if allowed else None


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
    (time/title/link moves, cancellation), but keeps a time the user set on it until the event itself gets
    another one; a row the bot FSM owns is NEVER touched; a feed event
    colliding with a MANUALLY planned row for the same (platform, native) and time ADOPTS that row
    (stamps the uid) instead of duplicating it.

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
    # spent attempt owes, so recreating the row cannot re-arm it instantly (see spent_attempt).
    terminal_attempts: dict[str, dict] = {}
    # FINISHED rows per UID (served, or user-stopped). A finished occurrence is never recreated as
    # a dispatchable row (see finished_row). Kept separate from the backoff index because the two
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
        sources = calendar_sources(data)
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
        if row.get("status") in TERMINAL:
            # A terminal row is past — it never matches, adopts, or gets touched. What it leaves
            # behind depends on how the run ENDED, and the two answers are opposites.
            if uid and is_over(row):
                # FINISHED (served, or the user stopped it or wanted no bot). This occurrence must
                # never be recreated as a dispatchable row. The occurrence match happens where the
                # event is known, so a stale week's finished run never suppresses this week's.
                finished_rows.setdefault(uid, []).append(row)
            elif uid:
                # UNSERVED failure: a retry is owed, but if the sweep dispatched for it, the
                # backoff that dispatch earned is owed too, and the row about to replace it is the
                # only thing left to carry it. Keep the NEWEST attempt per UID.
                attempted_at = as_utc(parse_iso(data.get("auto_join_last_attempt")))
                if attempted_at is not None:
                    held = terminal_attempts.get(uid)
                    previous = as_utc(parse_iso(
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

    # A date whose plan the person deleted is finished too, with no row to say so.
    uids = {ev["uid"] for ev in parsed.get("events", [])}
    for connection in {calendar_id, None} if legacy else {calendar_id}:
        for uid, at in (await store.deleted_plan_dates(user_id, connection, uids)).items():
            finished_rows.setdefault(uid, []).append({"data": {"scheduled_at": at}})

    out = {"created": [], "updated": [], "cancelled": []}
    # The earliest first, so a link two events share goes to the next meeting on it.
    latest = datetime.max.replace(tzinfo=timezone.utc)
    events = sorted(parsed.get("events", []),
                    key=lambda ev: as_utc(parse_iso(ev["scheduled_at"])) or latest)
    finished_uids = {ev["uid"] for ev in events if finished_row(finished_rows.get(ev["uid"], ()), ev)}
    # What a series' plan stands for: a finished occurrence says nothing about the plan of a later date.
    feed_times = {ev["uid"]: ev["scheduled_at"] for ev in events if ev["uid"] not in finished_uids}
    since = as_utc(parse_iso(parsed.get("since")))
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

    def _is_past(when: Any) -> bool:
        at = as_utc(parse_iso(when))
        return None not in (at, since) and at < since

    async def release(holder: dict, waiting: Optional[dict]) -> Any:
        return await _update_plan(store, user_id, holder["id"], {
            "platform": "unknown", "native_meeting_id": None, "constructed_meeting_url": None,
            "auto_join_waiting": waiting,
        })

    async def return_links() -> None:
        """Give a plan made by hand its link back once no meeting before it needs that link."""
        for plan in [r for r in rows if r.get("status") in _INTENT and not r.get("shared")]:
            data = plan.get("data") if isinstance(plan.get("data"), dict) else {}
            link = _remembered(data)
            if not link or plan.get("native_meeting_id"):
                continue
            holder = next((r for r in rows if not r.get("shared") and r.get("status") not in TERMINAL
                           and (r.get("platform"), r.get("native_meeting_id"))
                           == (link["platform"], link["native_meeting_id"])), None)
            if holder is not None:
                held = holder.get("data") if isinstance(holder.get("data"), dict) else {}
                if (holder.get("status") not in _INTENT or not is_managed(held) or _is_past(data.get("scheduled_at"))
                        or not _ranks_before(True, data.get("scheduled_at"),
                                             held.get("auto_join") is not False, held.get("scheduled_at"))):
                    continue
                released = await release(holder, LINK_IN_USE)
                if not isinstance(released, dict) or released.get("error"):
                    continue
                record_update(released)
            returned = await _update_plan(store, user_id, plan["id"], dict(link))
            if isinstance(returned, dict) and not returned.get("error"):
                record_update(returned)

    async def claim_link(ev: dict, holder: dict, auto_join: bool) -> bool:
        """Take ``ev``'s link from the event holding it when ``ev`` ranks before it. True when the
        link is free for ``ev``; otherwise its row waits without one. Never taken from a row
        the bot FSM owns. From one the user planned by hand only an armed event takes it, and only
        an earlier one, unless the plan's time is over."""
        held = holder.get("data") if isinstance(holder.get("data"), dict) else {}
        held_uid = next((s.get("uid") for s in calendar_sources(held) if s.get("id") == calendar_id),
                        held.get("calendar_uid"))
        held_when = (not held.get("calendar_scheduled_at") and feed_times.get(held_uid)) or held.get("scheduled_at")
        managed = is_managed(held)
        if managed:
            yields = _ranks_before(auto_join, ev["scheduled_at"], bool(held.get("auto_join", True)), held_when)
        else:
            over = _is_past(held.get("scheduled_at"))
            yields = over or (auto_join and held_when is not None
                              and _ranks_before(True, ev["scheduled_at"], True, held_when))
        if holder.get("status") in _INTENT and yields:
            waiting = LINK_IN_USE if managed else None if over else _waiting_with_link(holder)
            released = await release(holder, waiting)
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
            if finished and not follows_a_finished(row, ev):
                if not is_later(row, ev):
                    by_uid[ev["uid"]] = row  # a plan for nothing: retired below, like that of a cancelled event
                continue
            if outlives_its_event(data, since):
                continue
            ev = at_the_users_time(ev, data)
            updates: dict = {}
            if calendar_id:
                sources = calendar_sources(data)
                source = source_entry(
                    calendar_id, calendar_name, ev["uid"], auto_join_default,
                    bot_name=bot_name, metadata=ev.get("metadata"),
                )
                next_sources = replace_source(sources, source)
                if next_sources != sources:
                    updates.update(source_updates(
                        next_sources, user_set=auto_join_user_set(data),
                    ))
            if (data.get("title") or None) != ev["title"] and ev["title"]:
                updates["title"] = ev["title"]
            if data.get("scheduled_at") != ev["scheduled_at"]:
                updates["scheduled_at"] = ev["scheduled_at"]
                updates.update(attempt_reset(data, ev["scheduled_at"]))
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
                    if not _waits(data) or _remembered(data).get("native_meeting_id") not in (None, link[1]):
                        updates["auto_join_waiting"] = LINK_IN_USE
            elif data.get("auto_join_waiting"):
                updates["auto_join_waiting"] = None    # the event has no link any more
            # attendees follow the feed both ways — an invite list changes right up to the call
            if (data.get("attendees") or []) != (ev.get("attendees") or []):
                updates["attendees"] = ev.get("attendees") or []
            if not updates:
                continue
            updated = await _update_plan(store, user_id, row["id"], updates)
            if isinstance(updated, dict) and not updated.get("error"):
                index_link(updated)
                record_update(updated)
            continue

        # no row for this uid — adopt a manual plan on the same link for the same time, else create
        # (a link-less event has no native identity to adopt by — always creates)
        manual = by_native.get(link) if ev["native_meeting_id"] else None
        if ev["native_meeting_id"] and (manual is None or is_other_event(manual, ev, calendar_id)):
            # An earlier event may have the link of the plan this event joins.
            manual = next((r for r in rows if r.get("status") in _INTENT and not r.get("shared")
                           and (known := _remembered(r.get("data") or {}))
                           and (known["platform"], known["native_meeting_id"]) == link
                           and not is_other_event(r, ev, calendar_id)), manual)
        if finished and manual is not None and manual.get("status") in _INTENT:
            continue  # that plan is for another date: moving it here would send a bot to a finished one
        shared_with = manual if manual is not None and is_other_event(manual, ev, calendar_id) else None
        if manual is not None and shared_with is None:
            if manual.get("status") in _INTENT:
                wanted.add(manual["id"])
                manual_data = manual.get("data") or {}
                ev = at_the_users_time(ev, manual_data)
                sources = calendar_sources(manual_data)
                if calendar_id:
                    source = source_entry(
                        calendar_id, calendar_name, ev["uid"], auto_join_default,
                        bot_name=bot_name, metadata=ev.get("metadata"),
                    )
                    next_sources = replace_source(sources, source)
                    source_patch = source_updates(
                        next_sources, user_set=auto_join_user_set(manual_data),
                    )
                    source_patch["calendar_managed"] = bool(
                        manual_data.get("calendar_managed", False)
                    )
                else:
                    source_patch = {"calendar_uid": ev["uid"]}
                if manual_data.get("scheduled_at") != ev["scheduled_at"]:
                    source_patch["scheduled_at"] = ev["scheduled_at"]
                    source_patch.update(attempt_reset(manual_data, ev["scheduled_at"]))
                adopted = await _update_plan(store, user_id, manual["id"], source_patch)
                if isinstance(adopted, dict) and not adopted.get("error"):
                    index_link(adopted)
                    _remember(rows, adopted)
                    out["updated"].append({"id": adopted["id"], "native": adopted.get("native_meeting_id"),
                                           "status": adopted.get("status"),
                                           "when": (adopted.get("data") or {}).get("scheduled_at")})
            else:
                # an FSM row on that link (live/joining/stopping) — it IS this event's meeting.
                # Stamp the calendar identity onto it so the dashboard shows the link and the next
                # sweep matches it by UID; never create a sibling the auto-join sweep would send a
                # SECOND bot for, and never touch status / auto_join / scheduled_at.
                attached = await attach_live_source(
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
        # uninvited bot walks back into a meeting its owner has just stopped. Nothing to create: the occurrence is already in the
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
        spent = spent_attempt(terminal_attempts[ev["uid"]], ev) \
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
            calendar_source=source_entry(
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
    unreadable_uids = set(parsed.get("unreadable_uids", []))
    if unreadable_uids:
        log.warning("calendar sync: %d event(s) of user %s have a repeating rule that cannot be read; no new "
                    "meeting is planned for them", len(unreadable_uids), user_id)
    for uid in cancelled_uids:
        row = by_uid.get(uid)
        if row is None:
            # explicitly-cancelled uid whose row was already consumed above (or never existed)
            continue
        if row.get("status") not in _INTENT:
            continue
        data = row.get("data") if isinstance(row.get("data"), dict) else {}
        at = as_utc(parse_iso(data.get("scheduled_at")))
        still_ahead = None not in (at, since) and at >= since
        if uid in unreadable_uids and still_ahead:
            continue    # when the event happens is unknown, so what is planned stays until its time is over
        if uid not in parsed.get("cancelled_uids", ()) and outlives_its_event(data, since):
            continue
        if calendar_id:
            sources = calendar_sources(data)
            remaining = [source for source in sources if source.get("id") != calendar_id]
            # A row the calendar CREATED is the calendar's to retire; one the user planned only
            # loses its calendar stamp.
            managed = is_managed(data)
            if remaining or not managed:
                patch = source_updates(
                    remaining, user_set=auto_join_user_set(data),
                )
                if not remaining and not managed:
                    patch.pop("auto_join", None)
                updated = await _update_plan(
                    store, user_id, row["id"], patch,
                )
                if isinstance(updated, dict) and not updated.get("error"):
                    _remember(rows, updated)
                    out["updated"].append({"id": updated["id"],
                                           "native": updated.get("native_meeting_id"),
                                           "status": updated.get("status"),
                                           "when": (updated.get("data") or {}).get("scheduled_at")})
                continue
        if uid in quiet_uids and switched_off(data) and row["id"] not in wanted:
            # The other reading may have this date, and this row is all that remembers that the person
            # wants no bot for it. So it stays until its time is over.
            if still_ahead:
                continue
        try:
            deleted = await store.delete_planned_meeting(user_id, row["id"])
        except HoldRefusal:
            # The plan stays while a legal hold covers it, and sends no bot to a link whose event is gone;
            # a later sync cancels it.
            await _update_plan(store, user_id, row["id"], {"auto_join": False})
            continue
        if deleted:
            _forget(rows, row["id"])
            out["cancelled"].append({"id": row["id"], "native": row.get("native_meeting_id"),
                                     "status": "deleted", "when": None})

    await return_links()

    out["counts"] = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    return out
