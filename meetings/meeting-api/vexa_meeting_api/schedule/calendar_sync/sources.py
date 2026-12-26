"""Which calendars a meeting's row came from, and what they and the person said about its bot."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from vexa_meeting_api.schedule.calendar_sync.occurrences import as_utc, is_of, parse_iso, same_occurrence


def calendar_sources(data: dict) -> list[dict]:
    raw = data.get("calendar_sources")
    return [dict(source) for source in raw if isinstance(source, dict) and source.get("id")] \
        if isinstance(raw, list) else []


def source_entry(calendar_id: str, calendar_name: Optional[str], uid: str,
                  auto_join: bool, *, bot_name: Optional[str] = None,
                  metadata: Optional[dict] = None) -> dict:
    source = {"id": calendar_id, "name": calendar_name or "Calendar", "uid": uid,
              "auto_join": bool(auto_join), "bot_name": bot_name or "Vexa"}
    if metadata:
        source["event"] = metadata
    return source


def auto_join_user_set(data: dict) -> bool:
    """Has the USER pinned this row's auto-join with a PATCH? Their choice outranks the feed."""
    return bool(data.get("auto_join_user_set"))


def switched_off(data: dict) -> bool:
    """Did the person say, on this row, that they want no bot there?"""
    return auto_join_user_set(data) and not data.get("auto_join", True)


def at_the_users_time(ev: dict, data: dict) -> dict:
    """``ev`` at the time the USER set on its row with a PATCH. ``calendar_scheduled_at`` is the event's time
    they replaced: once the event moves to another occurrence (``same_occurrence``), the event's holds again."""
    if not same_occurrence(data.get("calendar_scheduled_at"), ev["scheduled_at"]):
        return ev
    return {**ev, "scheduled_at": data.get("scheduled_at")}


def outlives_its_event(data: dict, since: Optional[datetime]) -> bool:
    """Is the event's own time over (before ``since``) while the later one the USER set is still to come?
    The feed then has the series' next date, or nothing, and neither is about this row."""
    event_at, at = (as_utc(parse_iso(data.get(key))) for key in ("calendar_scheduled_at", "scheduled_at"))
    return None not in (event_at, at, since) and event_at < since <= at


def source_updates(sources: list[dict], *, user_set: bool = False) -> dict:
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


def replace_source(sources: list[dict], source: dict) -> list[dict]:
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


async def attach_live_source(store, user_id: int, row: dict, ev: dict, *,
                              calendar_id: Optional[str], calendar_name: Optional[str],
                              bot_name: Optional[str], auto_join_default: bool):
    """Attach this calendar's source to a row the bot FSM already owns — IDENTITY ONLY.

    An event whose meeting is ALREADY LIVE (the user sent a bot by hand, or an earlier occurrence
    is still running) must not import as a sibling row: the auto-join sweep would then dispatch a
    SECOND bot into the same room at the scheduled start.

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
        source = source_entry(
            calendar_id, calendar_name, ev["uid"], auto_join_default,
            bot_name=bot_name, metadata=ev.get("metadata"),
        )
        existing = calendar_sources(data)
        sources = replace_source(existing, source)
        if sources == existing and data.get("calendar_uid") == ev["uid"]:
            return None
    else:
        # legacy singular feed: never steal a row another UID already stamped
        if data.get("calendar_uid"):
            return None
        sources = None
    return await attach(user_id, row["id"], calendar_uid=ev["uid"], calendar_sources=sources)


def is_managed(data: dict) -> bool:
    """Did a calendar CREATE this row? Rows of the singular pre-plural feed carry only
    ``calendar_uid`` — no sources, no marker — and are the calendar's all the same."""
    return bool(data.get(
        "calendar_managed", bool(calendar_sources(data)) or bool(data.get("calendar_uid")),
    ))


def is_other_event(row: dict, ev: dict, calendar_id: Optional[str]) -> bool:
    """Does this row, holding ``ev``'s link, stand for a DIFFERENT calendar event?

    Within one calendar the UID decides. Across calendars one meeting may be listed under two UIDs,
    so another calendar's row is another event only when it is also at another time. A row with no
    calendar identity was planned or started by hand: a plan for another time is another meeting, and
    a plan with no time, or a meeting already started, is this event's."""
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    sources = calendar_sources(data)
    mine = next((s for s in sources if s.get("id") == calendar_id), None) if calendar_id else None
    if mine is not None:
        return mine.get("uid") != ev["uid"]
    uids = [s.get("uid") for s in sources] or [data.get("calendar_uid")]
    if not any(uids):
        return (row.get("status") == "scheduled" and as_utc(parse_iso(data.get("scheduled_at"))) is not None
                and not is_of(row, ev))
    if ev["uid"] in uids:
        return False
    return not calendar_id or not is_of(row, ev)
