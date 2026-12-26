"""The chat lines of a meeting, read back from its transcript."""
from __future__ import annotations

from typing import Callable, Optional

from fastapi import APIRouter, HTTPException, Header, Query, Request
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.machinery import read_log
from vexa_meeting_api.meeting.record.row_selection import resolve_owned_native, selected_row
from vexa_meeting_api.outputs.chat.segments import chat_messages
from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore


def build_router(store: TranscriptStore, *, log_event: Callable[..., dict]) -> APIRouter:
    """The one reading route."""
    router = APIRouter()

    # --- GET /bots/{platform}/{native_meeting_id}/chat → sealed api.v1 ChatMessagesResponse.
    # Captured chat is persisted as transcript segments with `source:'chat'` (the bot publishes each
    # line as a point-in-time segment), so this is a slice of one OWNED row's transcript — the one
    # ?meeting_id= names, else the newest on the link — live hash and durable rows alike, shaped as
    # ChatMessage, oldest first. Owner boundary: unknown/unowned native, or a meeting_id that is not
    # the caller's row on this link → 404. A row whose artifacts were erased has no chat left. ---
    @router.get("/bots/{platform}/{native_meeting_id}/chat")
    async def read_meeting_chat(
        request: Request,
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        if meeting_id is not None:
            meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        else:
            meeting_id = await resolve_owned_native(store, user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        doc = await store.get_transcript_by_id(user_id, meeting_id)
        await read_log.note_read(request, read_log.CHAT, read_log.What(meeting_id))
        messages = chat_messages((doc or {}).get("segments") or [])
        log_event(
            "chat_served", audience="user", span="bots.chat.read",
            user_id=user_id, meeting_id=str(meeting_id), fields={"messages": len(messages)},
        )
        return JSONResponse(content={"messages": messages})

    return router
