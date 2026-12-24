"""DELETE /bots/{platform}/{native_meeting_id} (api.v1): the route, and how each failure is answered.

The route triggers the stop and never moves the status of a meeting that has a bot: the bot leaves, and its own
lifecycle.v1 event ends the meeting.
"""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException

from vexa_meeting_api.bots.commands import (  # noqa: F401  chat, speak and the live settings change import from here
    SUPPORTED_PLATFORMS as _SUPPORTED_PLATFORMS,
    CommandPublisher,
    InMemoryCommandPublisher,
    NoActiveMeeting,
    UnsupportedPlatform,
    active_rows,
)
from vexa_meeting_api.bots.lifecycle.occurrence import TERMINAL_STATUSES
from vexa_meeting_api.bots.lifecycle.stop.errors import CommandBusUnavailable
from vexa_meeting_api.bots.lifecycle.stop.ports import StopRows, Workloads
from vexa_meeting_api.bots.lifecycle.stop.request import MeetingStop
from vexa_meeting_api.bots.lifecycle.stop.teardown import spawn_delete_left  # noqa: F401  bots/spawn imports it from here
from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import live_bot_guard

STOP_PATH = "/bots/{platform}/{native_meeting_id}"

#: Each failure of a stop has exactly one HTTP answer.
ANSWERS: dict[type[Exception], int] = {
    UnsupportedPlatform: 422,
    NoActiveMeeting: 404,
    CommandBusUnavailable: 503,
}


def build_stop_router(repo: StopRows, publisher: CommandPublisher, runtime: Optional[Workloads] = None,
                      system_webhook_sink: Any = None) -> APIRouter:
    """The user-stop route. `router.stop_meeting` is the same stop for the meeting delete and the account
    erase, which must end the bot first and read the failures as HTTP answers."""
    router = APIRouter()
    stop = MeetingStop(repo, publisher, runtime, system_webhook_sink)

    async def stop_meeting(user_id: int, platform: str, native_meeting_id: str,
                           background: Optional[BackgroundTasks] = None) -> dict:
        try:
            return await stop.stop_meeting(user_id, platform, native_meeting_id, background)
        except tuple(ANSWERS) as e:
            raise HTTPException(status_code=ANSWERS[type(e)], detail=str(e)) from e

    @router.delete(STOP_PATH, dependencies=[Depends(live_bot_guard("DELETE", STOP_PATH))])
    async def stop_bot(
        platform: str,
        native_meeting_id: str,
        background: BackgroundTasks,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            return await stop_meeting(user_id, platform, native_meeting_id, background)
        except HTTPException as e:
            if e.status_code != ANSWERS[NoActiveMeeting]:
                raise
            # A meeting the caller has is answered with the state it is in, so a retry reads as a success.
            # Only a room they never had is a 404.
            done = await already_stopped(repo, user_id, platform, native_meeting_id)
            if done is None:
                raise
            return done

    router.stop_meeting = stop_meeting   # type: ignore[attr-defined]
    return router


async def already_stopped(rows: StopRows, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
    """The answer to a stop with nothing left to stop: the caller's latest row for the room as
    `already_stopped` (ended) or `already_stopping` (a stop is under way); None when they never had the room,
    or when it cannot be read."""
    finder = getattr(rows, "find_latest", None)
    if finder is None:
        return None
    try:
        row = await finder(user_id, platform, native_meeting_id)
    except Exception:  # noqa: BLE001
        return None
    if not row:
        return None
    status = str(row.get("status") or "")
    return {
        "status": "already_stopped" if status in TERMINAL_STATUSES else "already_stopping",
        "meeting_status": status,
        "meeting_id": row.get("id"),
        "native_meeting_id": native_meeting_id,
        "also_stopped": [],
        "cancelled": [],
    }
