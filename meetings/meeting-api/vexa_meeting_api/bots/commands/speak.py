"""`POST` and `DELETE /bots/{platform}/{native_meeting_id}/speak` (api.v1): say a text in the meeting, stop saying it.

Only the meeting's owner speaks through its bot. A member of the meeting's workspace, whatever their role, and the
account that only pays for a room's meeting are answered 404, like a meeting that does not exist. The bot must have
been started with `voice_agent_enabled: true`; a row that does not say so is refused, never assumed on.

`queued` means that a listening bot received the command, not that the audio has played. The `request_id` is the
command's `id`, and every log line of the bot about it carries it. A stop needs no admitted bot and is never
rate-limited: stopping must always work. It goes only to bots started with the voice flag.

`VEXA_BOT_VOICE` says that the bots of this deployment have a voice. Without it both routes answer 409 and publish
nothing, so no bot is told to open or close its microphone.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, Request

from vexa_meeting_api.bots.commands.channel import CommandPublisher, bot_command_channel
from vexa_meeting_api.bots.commands.room import ActiveRows, active_rows
from vexa_meeting_api.bots.commands.speak_body import SpeakRefused, read_act
from vexa_meeting_api.bots.voice import bots_have_a_voice
from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import live_bot_guard
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.sharing.access_list import owns
from vexa_meeting_api.outputs.chat.rate_limit import ChatRateLimit

SPEAK_PATH = "/bots/{platform}/{native_meeting_id}/speak"

#: The platforms with a meeting a bot can be heard in.
SPEAK_PLATFORMS = frozenset({"google_meet", "teams", "zoom", "jitsi"})

#: Counted per meeting, across callers and replicas, on a key of its own: chat's count is untouched.
SPEAK_POSTS_PER_WINDOW = 6
SPEAK_WINDOW_SEC = 60
SPEAK_RATE_PREFIX = "speak:rate:meeting:"


def build_speak_router(repo: ActiveRows, publisher: CommandPublisher,
                       rate_limit: Optional[ChatRateLimit] = None) -> APIRouter:
    """The two routes. The per-meeting count lives in the command bus's Redis unless a `rate_limit` is given."""
    router = APIRouter()
    limit = rate_limit or ChatRateLimit(publisher, limit=SPEAK_POSTS_PER_WINDOW,
                                        window=SPEAK_WINDOW_SEC, prefix=SPEAK_RATE_PREFIX)

    @router.post(SPEAK_PATH, dependencies=[Depends(live_bot_guard("POST", SPEAK_PATH))])
    async def speak(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        meeting_id: Any = None
        request_id = uuid.uuid4().hex
        try:
            _require_speak_platform(platform)                                       # 422
            act, size = read_act(await request.body(), request_id)                  # 413, 422
            rows = await _own_rows(repo, user_id, platform, native_meeting_id)      # 404
            _require_deployment_voice("nothing was said")                           # 409
            meeting = _row_in_the_meeting(rows)                                     # 409
            meeting_id = meeting["id"]
            _require_voice(meeting)                                                 # 409
            await _take_a_turn(limit, meeting_id)                                   # 429, 503
            await _tell_bot(publisher, meeting_id, act)                             # 503, 409
        except SpeakRefused as refused:
            _log("bot_speak_refused", user_id, meeting_id,
                 {"reason": refused.reason, "status": refused.status_code})
            raise
        _log("bot_speak_queued", user_id, meeting_id, {"request_id": request_id, **size})
        return {
            "status": "queued",
            "request_id": request_id,
            "meeting_id": meeting_id,
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            **size,
        }

    @router.delete(SPEAK_PATH, dependencies=[Depends(live_bot_guard("DELETE", SPEAK_PATH))])
    async def stop_speaking(
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            _require_speak_platform(platform)
            rows = await _own_rows(repo, user_id, platform, native_meeting_id)
            _require_deployment_voice("there is nothing to stop")
            received = await _tell_bots_to_stop(publisher, _rows_with_voice(rows))
        except SpeakRefused as refused:
            _log("bot_speak_refused", user_id, None,
                 {"reason": refused.reason, "status": refused.status_code, "stop": True})
            raise
        _log("bot_speak_stop_sent", user_id, rows[0]["id"], {"bots": received})
        return {"status": "stop_sent", "bots": received}

    return router


def _require_speak_platform(platform: str) -> None:
    if platform not in SPEAK_PLATFORMS:
        raise SpeakRefused(422, "unsupported_platform",
                           f"a bot cannot speak on '{platform}' — supported: {', '.join(sorted(SPEAK_PLATFORMS))}")


async def _own_rows(repo: ActiveRows, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
    """The caller's own running rows, newest first."""
    rows = [row for row in await active_rows(repo, user_id, platform, native_meeting_id)
            if owns(row.get("user_id"), row.get("data"), user_id)]
    if not rows:
        raise SpeakRefused(404, "no_meeting",
                           "no running bot of yours in this meeting — only the meeting's owner can make "
                           "its bot speak")
    return rows


def _row_in_the_meeting(rows: list[dict]) -> dict:
    """The newest row whose bot is in the meeting and was not asked to leave."""
    for row in rows:
        if row.get("status") == "active" and not (row.get("data") or {}).get("stop_requested"):
            return row
    raise SpeakRefused(409, "not_in_meeting",
                       f"the bot is not in the meeting (status '{rows[0].get('status')}') — "
                       "it can speak once it has been admitted")


def _require_deployment_voice(outcome: str) -> None:
    if not bots_have_a_voice():
        raise SpeakRefused(409, "voice_not_configured",
                           f"bots cannot speak on this deployment: no voice is set up for them; {outcome}")


def _has_voice(meeting: dict) -> bool:
    return (meeting.get("data") or {}).get("voice_agent_enabled") is True


def _require_voice(meeting: dict) -> None:
    if not _has_voice(meeting):
        raise SpeakRefused(409, "voice_not_enabled",
                           "this bot was started without voice_agent_enabled: true, so it cannot speak — "
                           "start a bot with that flag")


def _rows_with_voice(rows: list[dict]) -> list[dict]:
    """The rows whose bots can be speaking."""
    speaking = [row for row in rows if _has_voice(row)]
    if not speaking:
        raise SpeakRefused(409, "voice_not_enabled",
                           "no bot of yours in this meeting was started with voice_agent_enabled: true; "
                           "there is nothing to stop")
    return speaking


async def _take_a_turn(limit: ChatRateLimit, meeting_id: int) -> None:
    """Count this request against the meeting's window. `Retry-After` says when the window turns."""
    try:
        retry_after = await limit.take(meeting_id)
    except Exception as e:  # noqa: BLE001  the count lives on the command bus
        raise _bus_down("nothing was said") from e
    if retry_after is not None:
        raise SpeakRefused(429, "rate_limited",
                           f"this meeting takes at most {limit.limit} speak requests every {limit.window} seconds; "
                           f"nothing was said — retry after {retry_after} s",
                           headers={"Retry-After": str(retry_after)})


async def _tell_bot(publisher: CommandPublisher, meeting_id: int, act: dict) -> None:
    try:
        receivers = await publisher.publish(bot_command_channel(meeting_id), json.dumps(act))
    except Exception as e:  # noqa: BLE001
        raise _bus_down("nothing was said") from e
    # How many subscribers received the act. None did: the bot has not subscribed yet, or it has gone.
    if isinstance(receivers, int) and receivers <= 0:
        raise SpeakRefused(409, "no_listener",
                           "no bot was listening in the meeting; nothing was said — retry once "
                           "the bot is in the meeting")


async def _tell_bots_to_stop(publisher: CommandPublisher, rows: list[dict]) -> int:
    """Send `speak_stop` to each of these bots; how many received it."""
    act = json.dumps({"action": "speak_stop"})
    received = 0
    try:
        for row in rows:
            receivers = await publisher.publish(bot_command_channel(row["id"]), act)
            received += isinstance(receivers, int) and receivers > 0
    except Exception as e:  # noqa: BLE001
        raise _bus_down("the stop was not sent") from e
    if not received:
        raise SpeakRefused(409, "no_listener", "no bot was listening in the meeting; there is nothing to stop")
    return received


def _bus_down(outcome: str) -> SpeakRefused:
    return SpeakRefused(503, "bus_unavailable", f"bot command bus (redis) unavailable; {outcome} — retry")


def _log(event: str, user_id: int, meeting_id: Any, fields: dict) -> None:
    """Who, which meeting, the request id and the length. Never the words: they are meeting content. Logging never
    fails a request."""
    try:
        log_event(event, audience="user", span="bots.speak", user_id=user_id,
                  meeting_id=str(meeting_id) if meeting_id is not None else None, fields=fields)
    except Exception:  # noqa: BLE001
        pass
