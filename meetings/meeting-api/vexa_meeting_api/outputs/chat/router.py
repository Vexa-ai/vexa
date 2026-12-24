"""The chat routes (api.v1): send a line, read what became of a send.

Only the meeting's owner sends: a line typed into the meeting speaks for the bot's owner, so
workspace membership does not reach these routes. The status read answers the sender only.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.bots.lifecycle.stop.router import CommandPublisher
from vexa_meeting_api.doors.inbound.regime import live_bot_guard
from vexa_meeting_api.outputs.chat.delivery import ChatDeliveryLedger
from vexa_meeting_api.outputs.chat.errors import (
    BotNotInMeeting,
    ChatBusUnavailable,
    ChatNotSupported,
    ChatRateExceeded,
    ChatStatusUnavailable,
    ChatTextRefused,
    NoActiveMeeting,
    NoBotListening,
    NoSuchChatSend,
    UnsupportedPlatform,
)
from vexa_meeting_api.outputs.chat.ports import ChatRows
from vexa_meeting_api.outputs.chat.rate_limit import ChatRateLimit
from vexa_meeting_api.outputs.chat.send import ChatSend, read_text, require_chat_platform, require_platform

SEND_PATH = "/bots/{platform}/{native_meeting_id}/chat"
STATUS_PATH = "/bots/{platform}/{native_meeting_id}/chat/{request_id}"

# Each typed failure has exactly one HTTP answer, checked in this order by the send.
ANSWERS: dict[type[Exception], int] = {
    UnsupportedPlatform: 422,
    ChatNotSupported: 422,
    ChatTextRefused: 422,
    NoActiveMeeting: 404,
    NoSuchChatSend: 404,
    BotNotInMeeting: 409,
    NoBotListening: 409,
    ChatRateExceeded: 429,     # carries Retry-After
    ChatBusUnavailable: 503,
    ChatStatusUnavailable: 503,
}


def build_chat_router(repo: ChatRows, publisher: CommandPublisher,
                      rate_limit: Optional[ChatRateLimit] = None,
                      ledger: Optional[ChatDeliveryLedger] = None) -> APIRouter:
    """The chat routes. The per-meeting limit and the delivery records live in the command bus's
    Redis unless a `rate_limit` or `ledger` is given."""
    router = APIRouter()
    sends = ledger or ChatDeliveryLedger(publisher)
    send = ChatSend(repo, publisher, rate_limit or ChatRateLimit(publisher), sends)

    @router.post(SEND_PATH, dependencies=[Depends(live_bot_guard("POST", SEND_PATH))])
    async def send_chat(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            require_chat_platform(platform)     # before the body is read: a caller with both faults reads this one
            return await send.send(user_id, platform, native_meeting_id, await read_text(request))
        except tuple(ANSWERS) as e:
            raise _answer(e) from e

    @router.get(STATUS_PATH)
    async def chat_send_status(
        platform: str,
        native_meeting_id: str,
        request_id: str,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            require_platform(platform)
            return await send_status(sends, user_id, platform, native_meeting_id, request_id)
        except tuple(ANSWERS) as e:
            raise _answer(e) from e

    return router


async def send_status(sends: ChatDeliveryLedger, user_id: int, platform: str,
                      native_meeting_id: str, request_id: str) -> dict:
    """What became of one send: `queued`, `posted`, `failed` with the bot's reason, or
    `unconfirmed`. Raises NoSuchChatSend for an id that is unknown, expired, another user's, or
    sent into a different meeting: the four are indistinguishable to the caller."""
    try:
        record = await sends.read(request_id)
    except Exception as e:  # noqa: BLE001 — the records live on the command bus
        raise ChatStatusUnavailable() from e
    if (record is None or record.get("user_id") != user_id
            or record.get("platform") != platform
            or record.get("native_meeting_id") != native_meeting_id):
        raise NoSuchChatSend()
    answer = {
        "request_id": request_id,
        "status": record["status"],
        "meeting_id": record.get("meeting_id"),
        "native_meeting_id": native_meeting_id,
    }
    if record["status"] == "failed":
        answer["reason"] = record.get("reason") or "unknown"
    return answer


def _answer(e: Exception) -> HTTPException:
    """The HTTPException for a typed failure, with `Retry-After` on a rate refusal."""
    headers = {"Retry-After": str(e.retry_after)} if isinstance(e, ChatRateExceeded) else None
    return HTTPException(status_code=ANSWERS[type(e)], detail=str(e), headers=headers)
