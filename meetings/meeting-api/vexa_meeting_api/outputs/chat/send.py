"""One chat send, as its ordered steps: the bot of the caller's meeting is handed a line to type.

`queued` means a listening bot received the line (acts.v1 `chat_send`), not yet that it appeared
in the meeting. The bot reports that later, and the delivery record keeps the outcome.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass

from fastapi import Request

from vexa_meeting_api.bots.lifecycle.stop.router import _SUPPORTED_PLATFORMS, CommandPublisher, active_rows
from vexa_meeting_api.bots.lifecycle.stop.user_stop import leave_command_channel
from vexa_meeting_api.outputs.chat.delivery import ChatDeliveryLedger
from vexa_meeting_api.outputs.chat.errors import (
    BotNotInMeeting,
    ChatBusUnavailable,
    ChatNotSupported,
    ChatRateExceeded,
    ChatTextRefused,
    NoActiveMeeting,
    NoBotListening,
    UnsupportedPlatform,
)
from vexa_meeting_api.outputs.chat.ports import ChatRows
from vexa_meeting_api.outputs.chat.rate_limit import ChatRateLimit

# The platforms whose bot can type into the meeting's chat.
CHAT_PLATFORMS = frozenset({"google_meet", "jitsi", "teams", "zoom"})

# The longest line handed to a bot, so one call cannot type a megabyte into somebody's meeting.
MAX_CHAT_CHARS = 2000

# The one status in which the bot is in the meeting and listening on its command channel: one in
# `needs_human_help` is stuck before admission, a `stopping` one is on its way out.
IN_MEETING_STATUSES = frozenset({"active"})


def require_platform(platform: str) -> None:
    if platform not in _SUPPORTED_PLATFORMS:
        raise UnsupportedPlatform(platform, _SUPPORTED_PLATFORMS)


def require_chat_platform(platform: str) -> None:
    """UnsupportedPlatform for a platform no bot joins; ChatNotSupported for one whose chat a bot
    cannot type into."""
    require_platform(platform)
    if platform not in CHAT_PLATFORMS:
        raise ChatNotSupported(platform, CHAT_PLATFORMS)


def chat_send_payload(text: str, request_id: str) -> dict:
    """The acts.v1 `ChatSend` body: exactly its declared fields."""
    return {"action": "chat_send", "text": text, "id": request_id}


@dataclass
class ChatSend:
    """The send over its ports."""

    rows: ChatRows
    publisher: CommandPublisher
    rate_limit: ChatRateLimit
    ledger: ChatDeliveryLedger

    async def send(self, user_id: int, platform: str, native_meeting_id: str, text: str) -> dict:
        """Hand `text` to the bot in the caller's meeting and answer `queued` with a request id."""
        meeting = await self._bot_in_meeting(user_id, platform, native_meeting_id)
        await self._count_against_limit(meeting["id"])

        request_id = uuid.uuid4().hex
        await self._hand_to_bot(meeting["id"], request_id, text, user_id=user_id,
                                platform=platform, native_meeting_id=native_meeting_id)

        _log_chat_queued(user_id, meeting["id"], len(text))
        return {
            "status": "queued",
            "request_id": request_id,
            "meeting_id": meeting["id"],
            "native_meeting_id": native_meeting_id,
        }

    async def _bot_in_meeting(self, user_id: int, platform: str, native_meeting_id: str) -> dict:
        """The caller's newest row whose bot is in the meeting and not asked to stop.
        NoActiveMeeting when they have no running row; BotNotInMeeting when none is in."""
        rows = await active_rows(self.rows, user_id, platform, native_meeting_id)
        if not rows:
            raise NoActiveMeeting()
        for row in rows:
            if row.get("status") in IN_MEETING_STATUSES and not (row.get("data") or {}).get("stop_requested"):
                return row
        raise BotNotInMeeting(rows[0].get("status"))

    async def _count_against_limit(self, meeting_id: int) -> None:
        """Count this post for the meeting. ChatRateExceeded past the limit; ChatBusUnavailable
        when the count cannot be taken."""
        try:
            retry_after = await self.rate_limit.take(meeting_id)
        except Exception as e:  # noqa: BLE001 — the count lives on the command bus: same failure
            raise ChatBusUnavailable() from e
        if retry_after is not None:
            raise ChatRateExceeded(self.rate_limit.limit, self.rate_limit.window, retry_after)

    async def _hand_to_bot(self, meeting_id: int, request_id: str, text: str, *, user_id: int,
                           platform: str, native_meeting_id: str) -> None:
        """Record the send as `queued`, then publish the act.

        The record is written first so a result the bot sends back at once finds it, and removed
        again when the act went nowhere: ChatBusUnavailable when the bus is down, NoBotListening
        when no subscriber received it."""
        try:
            await self.ledger.record(request_id, user_id=user_id, meeting_id=meeting_id,
                                     platform=platform, native_meeting_id=native_meeting_id)
            receivers = await self.publisher.publish(
                leave_command_channel(meeting_id), json.dumps(chat_send_payload(text, request_id)))
        except Exception as e:  # noqa: BLE001 — Redis unreachable: narrow, retryable
            await self._forget(request_id)
            raise ChatBusUnavailable() from e
        if isinstance(receivers, int) and receivers <= 0:
            await self._forget(request_id)
            raise NoBotListening()

    async def _forget(self, request_id: str) -> None:
        """Remove the record of a send that never went out; it expires on its own if this fails too."""
        try:
            await self.ledger.discard(request_id)
        except Exception:  # noqa: BLE001
            pass


async def read_text(request: Request) -> str:
    """The `text` of the request body (the sealed ChatSendRequest). ChatTextRefused when the
    body is not a JSON object carrying one, or it is blank or longer than MAX_CHAT_CHARS."""
    try:
        body = await request.json()
    except Exception as e:  # noqa: BLE001 — whatever made it unreadable, the caller sent no JSON
        raise ChatTextRefused('body must be JSON: {"text": "…"}') from e
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str) or not text.strip():
        raise ChatTextRefused("'text' must be a non-empty string")
    if len(text) > MAX_CHAT_CHARS:
        raise ChatTextRefused(f"'text' is longer than {MAX_CHAT_CHARS} characters")
    return text


def _log_chat_queued(user_id: int, meeting_id: int, chars: int) -> None:
    """`chat_send_queued`, span `bots.chat`. The length, never the text: a chat line is the
    person's own words."""
    try:
        from vexa_meeting_api.machinery.infra.logs import log_event

        log_event("chat_send_queued", audience="user", span="bots.chat",
                  user_id=user_id, meeting_id=str(meeting_id), fields={"chars": chars})
    except Exception:  # noqa: BLE001 — logging never fails a send
        pass
