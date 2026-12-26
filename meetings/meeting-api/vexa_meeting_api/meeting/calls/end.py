"""Ending a call's room: when its meeting ended, and when its meeting never started.

A room that outlives its meeting reads as a live call, and people would join it with nobody
transcribing.
"""
from __future__ import annotations

import asyncio
from typing import Optional

from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.notice import PLATFORM, ended_notice
from vexa_meeting_api.meeting.calls.one_writer import one_writer
from vexa_meeting_api.meeting.calls.seat import account_identity
from vexa_meeting_api.meeting.calls.start import PreparedCall

#: How long ending the room may take in all. What the meeting's owner is told of the end waits for it.
END_SEC = 20.0


async def end_call_room(calls: Calls, meeting_row: dict) -> None:
    """The call's meeting has ended. Mark the room ended first, then delete it if no person is in
    it; a person still in the room keeps their connection. Never raises: a step that
    fails or has no time left is passed over in silence, and the room's own timeouts end it."""
    if not isinstance(meeting_row, dict) or meeting_row.get("platform") != PLATFORM:
        return
    room = _room_of(meeting_row)
    if not room.startswith("call-"):      # a room on somebody's own LiveKit server is theirs to end
        return
    owner = account_identity(calls.config, room, meeting_row.get("user_id") or 0)
    try:
        async with asyncio.timeout(END_SEC):
            await _mark_ended(calls, room, ended_notice(meeting_row, owner=owner))
            if await _nobody_left(calls, room):
                await _delete(calls, room)
    except TimeoutError:
        pass


async def discard_call(calls: Calls, prepared: PreparedCall) -> None:
    """Remove the room of a call whose meeting never started. Never raises: the room's first-join
    timeout ends it anyway."""
    if prepared.notice is not None:
        await _delete(calls, prepared.native_meeting_id)


def _room_of(meeting_row: dict) -> str:
    """The room's name: the meeting's native id."""
    return str(meeting_row.get("native_meeting_id") or meeting_row.get("platform_specific_id") or "")


async def _mark_ended(calls: Calls, room: str, rebuilt: dict) -> None:
    """Add `ended` to the room's notice and look once whether it stayed. A writer that lost its time may have
    left a write with the room service that lands after this one, and that one does not say `ended`."""
    await _write_ended(calls, room, rebuilt)
    try:
        notice = await _notice(calls, room)
    except Exception:
        return
    if notice is not None and not notice.get("ended"):
        await _write_ended(calls, room, rebuilt)


async def _write_ended(calls: Calls, room: str, rebuilt: dict) -> None:
    """Add `ended` to what the notice says. When it cannot be read or held in time, write the one `rebuilt`
    from the meeting row all the same: an ended call must never read as going on."""
    ended = {"meeting_id": rebuilt["meeting_id"], "ended": True}
    try:
        async with one_writer(calls, room):
            await calls.rooms.update_metadata(room, {**(await _notice(calls, room) or rebuilt), **ended})
        return
    except Exception:
        pass
    try:
        await calls.rooms.update_metadata(room, rebuilt)
    except Exception:
        pass


async def _notice(calls: Calls, room: str) -> Optional[dict]:
    """The room's notice, or None when it holds none of a call."""
    notice = await calls.rooms.read_metadata(room)
    return notice if notice and notice.get("vexa_call") == 1 else None


async def _nobody_left(calls: Calls, room: str) -> bool:
    """True only when the room was read and holds no person (the listener is hidden and is not
    one). A failed read is False: nobody is disconnected on a guess."""
    try:
        people = [p for p in await calls.rooms.list_participants(room) if isinstance(p, dict) and not _hidden(p)]
    except Exception:
        return False
    return not people


async def _delete(calls: Calls, room: str) -> None:
    """Delete the room."""
    try:
        await calls.rooms.delete_room(room)
    except Exception:
        pass


def _hidden(p: dict) -> bool:
    return bool((p.get("permission") or {}).get("hidden"))
