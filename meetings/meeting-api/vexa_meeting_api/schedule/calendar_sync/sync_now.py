"""A person syncs their calendar now, and reads how the last sync went."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

from vexa_meeting_api.schedule.calendar_sync.connections import active_configs, fetch_configs
from vexa_meeting_api.schedule.calendar_sync.runner import sync_user_calendars
from vexa_meeting_api.schedule.calendar_sync.stamps import aggregate_stamps, read_stamp, store_stamp


@dataclass(frozen=True)
class UserSync:
    """What the calendar routes call. Runs the same pass as the periodic run, for one person."""

    store: Any
    redis_client: Any
    identity_url: str
    internal_secret: str
    publish: Optional[Callable[[int, dict], Awaitable[None]]] = None

    async def now(self, user_id: int, calendar_id: Optional[str] = None) -> Optional[dict]:
        """Sync the person's connections, or the one named, and return the stamp.

        None when the person has no such connection of their own; the route answers 404. A deleted
        connection is the periodic run's to retire, never one a person can sync.
        """
        configs = await fetch_configs(self.identity_url, self.internal_secret, user_id=user_id)
        selected = active_configs(configs, user_id, calendar_id)
        if not selected:
            return None
        stamps = await sync_user_calendars(
            self.store, self.redis_client, user_id, selected, publish=self.publish)
        if calendar_id is not None:
            return stamps[0]
        aggregate = aggregate_stamps(stamps)
        await store_stamp(self.redis_client, user_id, aggregate)
        return aggregate

    async def status(self, user_id: int, calendar_id: Optional[str] = None) -> Optional[dict]:
        """The last stamp, or None when no sync has run."""
        return await read_stamp(self.redis_client, user_id, calendar_id)


def build_user_sync(store: Any, redis_client: Any, *, identity_url: str, internal_secret: str,
                    publish: Optional[Callable[[int, dict], Awaitable[None]]] = None) -> UserSync:
    """The `UserSync` the start hands to the calendar routes."""
    return UserSync(store, redis_client, identity_url, internal_secret, publish)
