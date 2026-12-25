"""One user's fetch→parse→sync→stamp pass — shared by the periodic sweep AND the sync-now edge.

The dashboard's "Connect your calendar" panel needs IMMEDIATE feedback (paste → result), so the
same pass the background loop runs every ``CALENDAR_SYNC_INTERVAL_S`` is also callable on demand
for a single user. Both callers get the identical stamp shape that lands in redis
``cal:sync:{user_id}``: ``{last_sync, last_error, counts?}`` — the panel renders it as-is.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.schedule.calendar_sync.changeover import local_time_changeover
from vexa_meeting_api.schedule.calendar_sync.fetch import fetch_ics
from vexa_meeting_api.schedule.calendar_sync.ics import parse_ics
from vexa_meeting_api.schedule.calendar_sync.stamps import store_stamp
from vexa_meeting_api.schedule.calendar_sync.sync import sync_user

log = logging.getLogger(__name__)

UNREADABLE_FEED = "the feed couldn't be parsed as an ICS calendar"
FAILED_ON_OUR_SIDE = "the sync failed on our side; it is tried again on the next pass"


async def run_user_sync(
    store: Any,
    cfg: dict,
    *,
    publish: Optional[Callable[[int, dict], Awaitable[None]]] = None,
    now: Optional[datetime] = None,
    rows: Optional[list] = None,
    client: Any = None,
    writable_of: Optional[Callable[[int], Awaitable[Optional[set]]]] = None,
) -> dict:
    """Run one full sync of one connection → the status stamp. ``cfg`` is the connection as identity
    lists it: ``user_id``, ``ics_url``, ``auto_join``, ``calendar_id``, ``calendar_name``, ``bot_name``,
    ``legacy``, ``deleted``, ``paused``.

    Never raises: every failure mode becomes the stamp's ``last_error`` (fail loud to the USER,
    not to the sweep). ``publish`` (optional) is called per created/updated/cancelled row so live
    lists refresh. ``rows`` (optional) is the user's meeting rows, read ONCE per tick by the
    sweep and shared across that user's connections — ``sync_user`` keeps the list current as it
    writes. ``client`` (optional) is a shared pinned httpx client for the feed fetch."""
    user_id = cfg.get("user_id")
    moment = now or datetime.now(timezone.utc)
    stamp: dict = {"last_sync": moment.isoformat(), "last_error": None}
    try:
        # A tombstone (deleted) or a PAUSED (enabled: false) connection parses as an empty feed:
        # sync_user then strips this connection's sources and retires the rows only it managed.
        if cfg.get("deleted") or cfg.get("paused"):
            parsed = {"events": [], "cancelled_uids": []}
        else:
            text, fetch_err = await fetch_ics(cfg["ics_url"], client=client)
            if text is None:
                stamp["last_error"] = fetch_err or "fetch failed"
                return stamp
            try:
                # In a thread: a calendar of many years takes seconds to parse.
                parsed = await asyncio.to_thread(
                    parse_ics, text, now=moment, redact_values=(cfg.get("ics_url") or "",),
                    changeover=local_time_changeover())
            except Exception:  # noqa: BLE001 - whatever the parser trips on is in the feed
                stamp["last_error"] = UNREADABLE_FEED
                return stamp
        # The owner's CURRENT edit rights, read once per run: a series occurrence inherits its
        # workspace only while they may still write there. None → may write nowhere.
        if writable_of is None:
            from vexa_meeting_api.meeting.sharing.reader_directory import writable_from_env
            writable_of = writable_from_env()
        writable = await writable_of(user_id) if writable_of is not None else None
        result = await sync_user(store, user_id, parsed,
                                 writable_workspaces=writable,
                                 auto_join_default=bool(cfg.get("auto_join", True)),
                                 calendar_id=cfg.get("calendar_id"),
                                 calendar_name=cfg.get("calendar_name"),
                                 bot_name=cfg.get("bot_name"),
                                 legacy=bool(cfg.get("legacy")),
                                 rows=rows)
        stamp["counts"] = result.get("counts")
    except Exception as e:  # noqa: BLE001 - the person reads the stamp; the text may hold a feed's address or titles
        log.error("calendar sync failed on our side for user %s: %s", user_id, type(e).__name__)
        stamp["last_error"] = FAILED_ON_OUR_SIDE
        return stamp
    if publish is not None:
        try:
            for entry in (result.get("created", []) + result.get("updated", [])
                          + result.get("cancelled", [])):
                await publish(user_id, entry)
        except Exception as e:  # noqa: BLE001 - the rows are written; live lists catch up on their next read
            log.warning("calendar sync: live update failed for user %s: %s", user_id, type(e).__name__)
    return stamp


async def sync_user_calendars(store: Any, redis_client: Any, user_id: int, configs: list,
                              *, publish: Optional[Callable[[int, dict], Awaitable[None]]] = None,
                              client: Any = None) -> list:
    """Sync one person's connections and return the stamps of those they still have.

    Their meeting rows are read once and passed through every connection: ``sync_user`` keeps the list
    current as it writes, so a second calendar sees the first one's inserts. A deleted connection is
    synced too, as an empty feed, which is how its rows are retired; its stamp is neither stored nor
    returned, because the returned list is the roster the person reads back.
    """
    rows = await store.list_meetings(user_id)
    stamps = []
    for cfg in configs:
        stamp = await run_user_sync(store, cfg, publish=publish, rows=rows, client=client)
        if cfg.get("deleted"):
            continue
        stamp["calendar_id"] = cfg.get("calendar_id")
        stamp["calendar_name"] = cfg.get("calendar_name")
        await store_stamp(redis_client, user_id, stamp, cfg.get("calendar_id"))
        stamps.append(stamp)
    return stamps
