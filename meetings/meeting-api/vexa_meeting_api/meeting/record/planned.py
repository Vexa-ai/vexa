"""Changes to a planned meeting's row."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from fastapi import HTTPException

from vexa_meeting_api.doors.inbound.workspace_write import require_writable
from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens
from vexa_meeting_api.machinery.infra.instants import iso, parse_instant
from vexa_meeting_api.meeting.record import room_plan as _room_plan
from vexa_meeting_api.meeting.record.meeting_link import parse_meeting_url
from vexa_meeting_api.meeting.record.projection import own_row
from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore


def stored_planned_time(value, field: str):
    """A planned meeting's time as stored: an ISO-8601 instant in UTC, or None for no time. One sent
    in UTC is kept as it was written, so a client reads back the text it sent.

    The auto-join sweep reads only ISO-8601, so a time it could not read is refused here (422)
    rather than kept on a row whose bot would never come."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail=f"'{field}' must be an ISO8601 string")
    if not value.strip():
        return None
    at = parse_instant(value)
    if at is None:
        raise HTTPException(status_code=422, detail=f"'{field}' must be an ISO8601 string")
    text = value.strip()
    return text if text.endswith(("Z", "+00:00")) else iso(at)


def plan_title(value) -> "Optional[str]":
    """A plan's title as stored: trimmed, at most 512 characters, None for none."""
    if value is not None and not isinstance(value, str):
        raise HTTPException(status_code=422, detail="'title' must be a string")
    return (value or "").strip()[:512] or None


def plan_link(value) -> "tuple[str, Optional[str], Optional[str]]":
    """``(platform, native_meeting_id, meeting_url)`` of a plan's link, ``("unknown", None, None)`` for none.
    A host-only token (Zoom's `zak`) is never stored: the bot joins as a guest."""
    if value is not None and not isinstance(value, str):
        raise HTTPException(status_code=422, detail="'meeting_url' must be a string")
    meeting_url = strip_host_tokens((value or "").strip()) or None
    if not meeting_url:
        return "unknown", None, None
    parsed = parse_meeting_url(meeting_url)
    if parsed is None:
        raise HTTPException(status_code=422, detail="unrecognized 'meeting_url'")
    platform, native_id = parsed
    return platform, native_id, meeting_url


def plan_workspace(value, headers) -> "Optional[str]":
    """The workspace a plan is put in, None for none; only one the caller may write to (403 otherwise)."""
    if value is not None and not isinstance(value, str):
        raise HTTPException(status_code=422, detail="'workspace_id' must be a string")
    workspace_id = (value or "").strip() or None
    require_writable(workspace_id, headers)
    return workspace_id


async def patch_planned_row(store: TranscriptStore, redis: RedisBus, log_event: Callable[..., dict], user_id: int, meeting_id: int, payload, headers) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="body must be an object")

    updates: dict = {}
    if "title" in payload:
        updates["title"] = plan_title(payload["title"])
    if "scheduled_at" in payload:
        updates["scheduled_at"] = stored_planned_time(payload["scheduled_at"], "scheduled_at")
        # The person's own time: calendar sync keeps it until the event itself gets another one.
        updates["scheduled_at_user_set"] = True
    if "meeting_url" in payload:
        (updates["platform"], updates["native_meeting_id"],
         updates["constructed_meeting_url"]) = plan_link(payload["meeting_url"])
    if "workspace_id" in payload:
        updates["workspace_id"] = plan_workspace(payload["workspace_id"], headers)
    if "auto_join" in payload:
        if not isinstance(payload["auto_join"], bool):
            raise HTTPException(status_code=422, detail="'auto_join' must be a boolean")
        updates["auto_join"] = payload["auto_join"]
        # A per-meeting choice, marked as the user's: calendar sync derives `auto_join` from
        # the connected calendars' policy on every pass, and stands down on a marked row.
        updates["auto_join_user_set"] = True
    plan, err = _room_plan.parse(payload)
    invitees, err2 = _room_plan.attendees(payload)
    if err or err2:
        raise HTTPException(status_code=422, detail=err or err2)
    if plan or invitees is not None:
        if not _room_plan.switched_on(headers=headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        updates.update(plan)
        if invitees is not None:
            updates["attendees"] = invitees
    if not updates:
        raise HTTPException(status_code=422, detail="no editable fields in body")

    row = await store.update_planned_meeting(user_id, meeting_id, updates)
    if row is None:
        raise HTTPException(status_code=404, detail="Meeting not found")
    if row.get("error") == "conflict":
        raise HTTPException(
            status_code=409, detail="Meeting is no longer planned (bot lifecycle owns it)"
        )
    if row.get("error") == "duplicate":
        raise HTTPException(status_code=409, detail="Another active meeting uses that link")
    log_event(
        "meeting_plan_updated", audience="user", span="meetings.plan.update",
        user_id=user_id, meeting_id=str(meeting_id),
        fields={"keys": sorted(updates.keys()), "status": row.get("status")},
    )
    await publish_user_meeting_status(
        redis, user_id=user_id, meeting_id=meeting_id,
        native_id=row.get("native_meeting_id"), status=row.get("status"),
        when=(row.get("data") or {}).get("scheduled_at"), log_event=log_event,
    )
    # The raw ICS event snapshot never rides a response — on ANY read path, and the PATCH's
    # echo of the updated row is one (it would carry the
    # source's uid + event.resolved_start/calendar/component). Projected HERE, at the response
    # edge, so both the row-id and the native-keyed alias get it and the STORED row — which
    # calendar sync reconciles against — keeps the snapshot.
    #
    # `viewer_is_owner=True` is a property of the write, not an assumption: `update_planned_meeting`
    # selects `WHERE Meeting.id == meeting_id AND Meeting.user_id == user_id` (the fake mirrors it
    # with the same guard) and returns None otherwise, so a non-owner never reaches this line —
    # PATCH has no share or workspace branch. The echo is the owner reading their own row back.
    return own_row(row)
