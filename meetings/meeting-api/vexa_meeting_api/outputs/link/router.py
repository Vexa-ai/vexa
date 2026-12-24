"""The link route: GET /link/events, held open until something about the person's calls is new."""
from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import PlainTextResponse

from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.outputs.link import events
from vexa_meeting_api.outputs.link.events import LINK_WAIT_MAX_S
from vexa_meeting_api.outputs.link.open_reads import OpenReads, TooManyOpenReads
from vexa_meeting_api.outputs.transcripts.ports import TranscriptStore

EVENTS_PATH = "/link/events"


def build_router(store: TranscriptStore, redis: Any = None, *,
                 resolve_user: Callable[[Optional[str]], int],
                 log_event: Callable[..., Any] = log_event) -> APIRouter:
    """The link router. `redis` counts each person's open reads across replicas; without one
    they are counted in this process. `resolve_user` reads the caller from `x-user-id`."""
    router = APIRouter()
    open_reads = OpenReads(redis)

    @router.get(EVENTS_PATH)
    async def link_events(
        request: Request,
        cursor: str = Query("", max_length=4096, description=(
            "The `cursor` line of the previous answer; empty to start.")),
        timeout_sec: int = Query(LINK_WAIT_MAX_S, ge=1, le=LINK_WAIT_MAX_S, description=(
            f"How long to wait for something new (1-{LINK_WAIT_MAX_S} s).")),
        x_user_id: Optional[str] = Header(default=None),
        x_user_workspaces: Optional[str] = Header(default=None),
    ):
        """The person's calls as events, one JSON object per line after a first line `cursor <c>`:
        `{"type": "system", "event": "status", "meeting": {...}, "status", "previous"}` when a call
        changes state, `{"type": "transcript", "meeting": {...}, "index", "segment_id", "start",
        "absolute_start_time", "speaker", "text"}` per line a running call finished (`index` counts
        finished lines; a line re-worded after it went out comes again under its segment_id), and
        `{"type": "system", "event": "access_ended", "meeting": {"id"}}` once when a call they followed
        can no longer be read by them. `meeting.access` is `owner`, `viewer` (shared with them) or
        `workspace` (bound to a workspace of theirs). Blocks up to `timeout_sec` until there is
        something; pass the cursor back each time."""
        user_id = resolve_user(x_user_id)
        try:
            async with open_reads.slot(user_id):
                body = await events.read_events(
                    request, store, cursor=cursor, timeout_sec=timeout_sec, user_id=user_id,
                    member_workspaces=_workspaces(x_user_workspaces), log_event=log_event,
                )
        except TooManyOpenReads:
            log_event("link_events_busy", audience="system", level="warning", span="link.events",
                      user_id=user_id)
            return PlainTextResponse("too many open reads\n", status_code=429,
                                     headers={"Retry-After": str(int(events.LINK_POLL_S) + 1)})
        return PlainTextResponse(body)

    return router


def _workspaces(header: Optional[str]) -> "set[str]":
    """The workspaces in the gateway's `x-user-workspaces` header. Read once when the read
    opens: a member removed meanwhile still reads until this read ends."""
    return {w.strip() for w in (header or "").split(",") if w.strip()}
