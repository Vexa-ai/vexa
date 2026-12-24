"""The one route over the read log: a search. No route adds, changes or removes a row.

An instance admin searches every row. The owner of a workspace searches the reads of the meetings that were in
that workspace when they were read.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from vexa_meeting_api.doors.inbound.caller import instant_param, resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.doors.outbound.workspace_roles import RoleUnavailable, WorkspaceRoles
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.machinery.read_log.record import ReadLog

#: The number of a meeting's or a user's row is a 32-bit integer.
LARGEST_ID = 2**31 - 1
MAX_ROWS = 500


def build_router(read_log: ReadLog, *, is_admin: Callable[[int], Awaitable[bool]], roles: WorkspaceRoles) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_person)])

    async def may_search(user_id: int, workspace_id: Optional[str]) -> str:
        """``operator`` or ``owner``: what lets this person search. 403 otherwise."""
        if await is_admin(user_id):
            return "operator"
        if workspace_id:
            try:
                if await roles.role_of(user_id, workspace_id) == "owner":
                    return "owner"
            except RoleUnavailable:
                raise HTTPException(status_code=503, detail="Your role in this workspace could not be read; try again")
        raise HTTPException(status_code=403, detail=(
            "Only an instance admin may search the read log, or the owner of a workspace with its 'workspace_id'"))

    @router.get("/read-log")
    async def search_read_log(
        meeting_id: Optional[int] = Query(default=None, ge=1, le=LARGEST_ID),
        person: Optional[int] = Query(default=None, ge=1, le=LARGEST_ID, description=(
            "The user id of the reader, or of the person a workspace's agent answered.")),
        workspace_id: Optional[str] = Query(default=None, min_length=1, max_length=255, description=(
            "Only meetings that were in this workspace when they were read. The owner of a workspace has to give it.")),
        since: Optional[str] = Query(default=None, description="ISO-8601. Reads at or after it."),
        until: Optional[str] = Query(default=None, description="ISO-8601. Reads before it."),
        limit: int = Query(default=100, ge=1, le=MAX_ROWS),
        cursor: Optional[str] = Query(default=None, max_length=80, description="The `next` of the previous answer."),
        x_user_id: Optional[str] = Header(default=None),
    ):
        """Who read which meeting, transcript or recording, and when, newest first."""
        user_id = resolve_user_id(x_user_id)
        searched_as = await may_search(user_id, workspace_id)
        found = [] if read_log.rows is None else await read_log.rows.search(
            meeting_id=meeting_id, person=person, workspace_id=workspace_id,
            since=instant_param(since, "since"), until=instant_param(until, "until"),
            before=_position(cursor), limit=limit + 1)
        page = found[:limit]
        log_event("read_log_searched", audience="operator", span="read_log.search", user_id=user_id,
                  fields={"as": searched_as, "workspace": workspace_id, "meeting": meeting_id, "person": person,
                          "rows": len(page)})
        return {"enabled": read_log.enabled, "reads": page, "next": _cursor(page[-1]) if len(found) > limit else None}

    return router


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _cursor(row: dict) -> str:
    since_epoch = row["read_at"] - _EPOCH
    micros = (since_epoch.days * 86_400 + since_epoch.seconds) * 1_000_000 + since_epoch.microseconds
    return f"{micros}-{row['id']}"


def _position(cursor: Optional[str]) -> Optional[tuple]:
    if cursor is None:
        return None
    micros, _, row_id = cursor.partition("-")
    try:
        if not (micros.isascii() and micros.isdigit() and row_id.isalnum()):
            raise ValueError
        return _EPOCH + timedelta(microseconds=int(micros)), row_id
    except (ValueError, OverflowError):
        raise HTTPException(status_code=422, detail="'cursor' must be the 'next' of an earlier answer")
