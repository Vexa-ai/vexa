"""Starting a call: create the room with its notice, and hand back the listener's invocation block.

The room exists before the meeting row and the listener do; `record_meeting` names the row in the
room once it exists, so whoever reads the room's metadata finds its meeting.
"""
from __future__ import annotations

import asyncio
import re
import secrets
from dataclasses import dataclass
from typing import Optional

from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.errors import CallRequestRefused, CallsNotDeployed
from vexa_meeting_api.meeting.calls.limits import CallLimits
from vexa_meeting_api.meeting.calls.livekit_tokens import listener_token
from vexa_meeting_api.meeting.calls.notice import room_notice
from vexa_meeting_api.meeting.calls.one_writer import one_writer
from vexa_meeting_api.meeting.calls.seat import account_identity
from vexa_meeting_api.machinery.infra.logs import log_event

SESSION_ID_RE = re.compile(r"^s-[0-9a-f]{8,64}$")
#: The listener's token outlives the call's longest duration by this much (joining late, reconnecting).
LISTENER_TOKEN_MARGIN_SEC = 600


@dataclass(frozen=True)
class PreparedCall:
    native_meeting_id: str
    transcribed: bool
    #: invocation.v1 `call`. Carries the listener's token: never stored, never logged.
    invocation: dict
    #: `meeting.data.call`: what a reader of the meeting may see.
    data: dict
    #: The room's metadata: the notice, its owner and session. None for a room that is not ours.
    notice: Optional[dict]


async def prepare_call(calls: Optional[Calls], *, user_id: int, session_id: Optional[str],
                       transcribe: Optional[bool], limits: Optional[CallLimits] = None) -> PreparedCall:
    """Create the room and the listener's block. Raises `CallsNotDeployed`, `CallsMisconfigured`,
    or `CallRequestRefused` with a message a 422 can carry."""
    if calls is None:
        raise CallsNotDeployed("calls are not deployed here: no LiveKit server is configured")
    limits = limits or CallLimits.from_env()
    _check_session_id(session_id)
    transcribed = _transcribed(transcribe, limits)
    room = new_room_name()
    notice = room_notice(owner=account_identity(calls.config, room, user_id), session_id=session_id, transcribed=transcribed, limits=limits)
    await calls.rooms.create_room(
        room, metadata=notice,
        empty_timeout_sec=limits.first_join_timeout_sec,
        departure_timeout_sec=limits.empty_grace_sec,
        max_participants=limits.max_participants,
    )
    return PreparedCall(
        native_meeting_id=room,
        transcribed=transcribed,
        invocation=listener_block(
            calls.config.internal_url, room,
            listener_token(calls.config, room=room, ttl_sec=limits.max_duration_sec + LISTENER_TOKEN_MARGIN_SEC),
            limits),
        data=_meeting_data(calls, room, session_id, transcribed, limits),
        notice=notice,
    )


#: Tries at naming the meeting row in its room, and the pause between two of them.
RECORD_MEETING_TRIES = 2
RECORD_MEETING_PAUSE_S = 0.5


async def record_meeting(calls: Calls, prepared: PreparedCall, meeting_id: int) -> bool:
    """Name the meeting row in the room's metadata once it exists: agent-api binds a call to its
    session only when the row it is told matches this one. Answers whether the room is named. A room that
    is not ours (a person's own server) carries no notice and is not named. What the notice says by now stays:
    a link renewed meanwhile, or that the call has ended. Never raises: the meeting and its listener already
    exist, so a room that could not be named is logged, the caller is told, and the call goes on."""
    if prepared.notice is None:
        return False
    room, error = prepared.native_meeting_id, ""
    for attempt in range(RECORD_MEETING_TRIES):
        if attempt:
            await asyncio.sleep(RECORD_MEETING_PAUSE_S)
        try:
            async with one_writer(calls, room):
                notice = await calls.rooms.read_metadata(room)
                if notice is None:      # the call ended meanwhile and its room is gone
                    error = "NoSuchCall"
                    break
                await calls.rooms.update_metadata(room, {**notice, "meeting_id": int(meeting_id)})
            return True
        except Exception as exc:  # noqa: BLE001 — any failure of the room service
            error = type(exc).__name__
    log_event("call_room_not_named", audience="system", level="warning", span="calls.start",
              meeting_id=str(meeting_id), fields={"room": room, "error": error})
    return False


def new_room_name() -> str:
    return f"call-{secrets.token_hex(6)}"


def _check_session_id(session_id: Optional[str]) -> None:
    """Refuse a `session_id` that is not a session id (`s-...`)."""
    if session_id is not None and (not isinstance(session_id, str) or not SESSION_ID_RE.match(session_id)):
        raise CallRequestRefused("'session_id' must be a session id (s-…)")


def _transcribed(transcribe: Optional[bool], limits: CallLimits) -> bool:
    """A call is transcribed unless the caller turns it off and the deployment lets callers do so
    (`CALL_TRANSCRIPTION_SWITCHABLE`); otherwise turning it off is refused."""
    if transcribe is None:
        return True
    if not isinstance(transcribe, bool):
        raise CallRequestRefused("'transcribe' must be true or false")
    if transcribe is False and not limits.transcription_switchable:
        raise CallRequestRefused("calls on this deployment are always transcribed "
                                 "(CALL_TRANSCRIPTION_SWITCHABLE is off)")
    return transcribe


def listener_block(url: str, room: str, token: str, limits: CallLimits, *, own_server: bool = False) -> dict:
    """invocation.v1 `call`: where the listener connects, its subscribe-only token, and how long it stays.
    `own_server`: the server is a person's, so the listener checks every address it names."""
    return {
        "url": url,
        **({"ownServer": True} if own_server else {}),
        "room": room,
        "token": token,
        "maxDurationSec": limits.max_duration_sec,
        "emptyGraceSec": limits.empty_grace_sec,
        "firstJoinTimeoutSec": limits.first_join_timeout_sec,
        "screenShareAudio": limits.screen_share_audio,
    }


def _meeting_data(calls: Calls, room: str, session_id: Optional[str], transcribed: bool,
                  limits: CallLimits) -> dict:
    """`meeting.data.call`: room, public url, session, and the limits a reader may see."""
    return {"room": room, "url": calls.config.url, "session_id": session_id, "transcribed": transcribed,
            "transcription_switchable": limits.transcription_switchable,
            "max_duration_sec": limits.max_duration_sec}
