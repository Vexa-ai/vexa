"""The periodic run: every person with a calendar connection is synced, a few at a time."""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.schedule.calendar_sync.connections import CalendarConfigsUnavailable, fetch_configs
from vexa_meeting_api.schedule.calendar_sync.fetch import build_ics_client
from vexa_meeting_api.schedule.calendar_sync.runner import sync_user_calendars
from vexa_meeting_api.schedule.calendar_sync.stamps import aggregate_stamps, store_stamp

log = logging.getLogger("meeting_api.entrypoint")

# People synced at once. They are independent, so a run takes as long as its slowest few;
# the bound keeps the database pool and the outbound fetches within a small budget.
CALENDAR_SYNC_CONCURRENCY = 4


async def sync_all_users(store: Any, redis_client: Any, *, identity_url: str, internal_secret: str,
                         publish: Optional[Callable[[int, dict], Awaitable[None]]] = None) -> None:
    """One run over every connection identity lists, deleted ones included.

    The loop in `boot.loops_outbound` calls this under the `calendar-sync` lock between replicas:
    nothing else stops two of them from fetching every feed twice. One person's failure is logged
    and never stops the others.
    """
    try:
        configs = await fetch_configs(identity_url, internal_secret)
    except CalendarConfigsUnavailable as exc:
        log.warning("calendar sync skipped this tick: %s", exc)
        return
    by_user: dict[int, list[dict]] = {}
    for config in configs:
        by_user.setdefault(config["user_id"], []).append(config)
    if not by_user:
        return
    limit = asyncio.Semaphore(CALENDAR_SYNC_CONCURRENCY)

    async def one_user(user_id: int, configs: list, client: Any) -> None:
        async with limit:
            try:
                stamps = await sync_user_calendars(
                    store, redis_client, user_id, configs, publish=publish, client=client)
            except Exception as e:
                log.error("calendar sync failed for user %s: %s", user_id, type(e).__name__)
                return
            if stamps:
                await store_stamp(redis_client, user_id, aggregate_stamps(stamps))

    # One pinned client for the whole run: every fetch shares its connection pool.
    async with build_ics_client() as client:
        await asyncio.gather(*(one_user(user_id, configs, client) for user_id, configs in by_user.items()))
