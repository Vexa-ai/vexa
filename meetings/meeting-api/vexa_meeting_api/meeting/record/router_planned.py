"""Planned meetings: made, moved, given an intent, exported to a calendar, deleted."""
from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Header, Query, Request, Response
from fastapi.responses import JSONResponse

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.doors.inbound.workspace_write import require_writable
from vexa_meeting_api.doors.outbound.meeting_url import strip_host_tokens
from vexa_meeting_api.meeting.record import room_plan as _room_plan
from vexa_meeting_api.meeting.record.delete import MeetingDeletion, scheduled_body
from vexa_meeting_api.meeting.record.meeting_link import parse_meeting_url
from vexa_meeting_api.meeting.record.planned import patch_planned_row, stored_planned_time
from vexa_meeting_api.meeting.record.projection import own_row
from vexa_meeting_api.meeting.record.row_selection import resolve_owned_native, selected_row
from vexa_meeting_api.meeting.record.status_publish import publish_user_meeting_status

if TYPE_CHECKING:
    from vexa_meeting_api.outputs.transcripts.ports import RedisBus, TranscriptStore

# The two INTENT states the USER owns (pre-FSM). The user dropdown is the source of truth for
# these; they sit BEFORE `requested` and are NEVER passed to the bot FSM (LifecycleSink.apply_change).
_INTENT_STATUSES = frozenset({"idle", "scheduled"})

# FSM-owned values the intent endpoint MUST reject (422) — the bot lifecycle owns everything from
# `requested` onward (bots/lifecycle/status.py); the user cannot set these directly.
_FSM_OWNED_STATUSES = frozenset({
    "requested", "joining", "awaiting_admission", "needs_help",
    "active", "stopping", "completed", "failed",
})


def build_router(store: TranscriptStore, redis: RedisBus, deletion: MeetingDeletion, *, log_event: Callable[..., dict]) -> APIRouter:
    """The routes. Mounted after the sharing routes: PATCH /meetings/{id}/access has the pair's length."""
    router = APIRouter()

    # --- POST /meetings → CREATE a PLANNED meeting (intent status, NO bot spawned). The user plans a
    # meeting ahead of time — with or without a meeting link, with or without a time. Status starts at
    # `scheduled` (time given) or `idle`. A later POST /bots for the same (platform, native) CLAIMS the
    # row in place (bots.spawn create_meeting_guarded), so the plan, its workspace bind, and the eventual
    # transcript share ONE row. Link-less plans use platform='unknown' + NULL native id and are addressed
    # by ROW id (PATCH/DELETE below). ---
    @router.post("/meetings", status_code=201)
    async def create_planned_meeting(
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")

        title = payload.get("title")
        if title is not None and not isinstance(title, str):
            raise HTTPException(status_code=422, detail="'title' must be a string")
        title = (title or "").strip()[:512] or None

        scheduled_at = stored_planned_time(payload.get("scheduled_at"), "scheduled_at")

        meeting_url = payload.get("meeting_url")
        if meeting_url is not None and not isinstance(meeting_url, str):
            raise HTTPException(status_code=422, detail="'meeting_url' must be a string")
        # a host-only token (Zoom's `zak`) is never stored — the bot joins as a guest
        meeting_url = strip_host_tokens((meeting_url or "").strip()) or None
        platform, native_id = "unknown", None
        if meeting_url:
            parsed = parse_meeting_url(meeting_url)
            if parsed is None:
                raise HTTPException(status_code=422, detail="unrecognized 'meeting_url'")
            platform, native_id = parsed

        workspace_id = payload.get("workspace_id")
        if workspace_id is not None and not isinstance(workspace_id, str):
            raise HTTPException(status_code=422, detail="'workspace_id' must be a string")
        workspace_id = (workspace_id or "").strip() or None
        require_writable(workspace_id, request.headers)

        auto_join = payload.get("auto_join", True)
        if not isinstance(auto_join, bool):
            raise HTTPException(status_code=422, detail="'auto_join' must be a boolean")

        # A ROOM'S PLANNED CALL (rooms): the room, its agenda and calendar event, its invitees.
        plan, err = _room_plan.parse(payload)
        invitees, err2 = _room_plan.attendees(payload)
        if err or err2:
            raise HTTPException(status_code=422, detail=err or err2)
        if (any(v for v in plan.values()) or invitees) and not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        row = await store.create_planned_meeting(
            user_id, platform=platform, native_meeting_id=native_id,
            title=title, scheduled_at=scheduled_at, meeting_url=meeting_url,
            workspace_id=workspace_id, auto_join=auto_join,
            **({"attendees": invitees} if invitees else {}),
            **({"room_plan": {k: v for k, v in plan.items() if v}} if plan else {}),
        )
        if isinstance(row, dict) and row.get("error") == "duplicate":
            raise HTTPException(
                status_code=409,
                detail=f"A meeting already exists for {platform}/{native_id}",
            )
        log_event(
            "meeting_planned", audience="user", span="meetings.plan",
            user_id=user_id, meeting_id=str(row.get("id")),
            fields={"status": row.get("status"), "platform": platform,
                    "scheduled_at": scheduled_at, "has_link": native_id is not None},
        )
        await publish_user_meeting_status(
            redis, user_id=user_id, meeting_id=row.get("id"), native_id=native_id,
            status=row.get("status"), when=scheduled_at, log_event=log_event,
        )
        return JSONResponse(status_code=201, content=own_row(row))

    # --- POST /meetings/calendar-sync → SYNC BACK (rooms, PLAN-8H 8.4). The flows worker's calendar
    # sensor reports a change to the owner's calendar event (`calendar.event.updated|cancelled`) as
    # that owner; every room call of theirs whose `calendar_event_ref` is that event follows it — its
    # time, or `cancelled_at`. Not on the edge (no gateway row): the internal tier calls it.
    @router.post("/meetings/calendar-sync")
    async def planned_meeting_calendar_sync(request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(body, dict) or not isinstance(body.get("event_id"), str) or body.get("status") not in ("updated", "cancelled"):
            raise HTTPException(status_code=422, detail="event_id and status (updated|cancelled) are required")
        synced, changes = [], []
        # Only a planned row takes an update (update_planned_meeting refuses any other status).
        for row in await store.list_meetings(user_id, status=tuple(sorted(_INTENT_STATUSES))):
            updates = _room_plan.sync_updates(row, event_id=body["event_id"], status=body["status"],
                                              start=body.get("start"), end=body.get("end"))
            if not updates:
                continue
            out = await store.update_planned_meeting(user_id, row["id"], updates)
            if out and not out.get("error"):
                synced.append(row["id"])
                d = row.get("data") or {}
                change = {"meeting_id": row["id"], "room": d.get("room"), "title": d.get("title") or "Call",
                          "status": "cancelled" if updates.get("cancelled_at") else "updated"}
                if updates.get("scheduled_at"):
                    change["start"] = updates["scheduled_at"]
                changes.append(change)
        log_event("meeting_calendar_synced", audience="user", span="meetings.plan.calendar_sync",
                  user_id=user_id, fields={"status": body["status"], "rows": len(synced)})
        return {"synced": synced, "changes": changes}

    # --- GET /meetings/{meeting_id}/ics → the planned call as an iCalendar event, for its creator to
    # send from their own calendar when none is connected (rooms). Owner only; never sent here.
    @router.get("/meetings/{meeting_id}/ics")
    async def planned_meeting_ics(meeting_id: int, request: Request,
                                  x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        if not _room_plan.switched_on(headers=request.headers):
            raise HTTPException(status_code=403, detail=_room_plan.refusal())
        row = next((m for m in await store.list_meetings(user_id, meeting_id=meeting_id)
                    if m.get("id") == meeting_id and not m.get("shared")), None)
        if row is None:
            raise HTTPException(status_code=404, detail="Meeting not found")
        body = _room_plan.ics(row)
        if body is None:
            raise HTTPException(status_code=409, detail="this meeting has no time yet")
        return Response(content=body, media_type="text/calendar; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'})

    # --- PATCH /meetings/{meeting_id} → EDIT a PLANNED meeting by ROW id (title / time / link /
    # workspace / auto_join). Owner-scoped; refused (409) once the row advanced into the bot FSM —
    # the FSM is never fought. `scheduled_at: null` clears the time (status flips to `idle`);
    # `meeting_url: null` detaches the link (row becomes link-less). ---
    @router.patch("/meetings/{meeting_id}")
    async def patch_planned_meeting(
        meeting_id: int,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        row = await patch_planned_row(store, redis, log_event, user_id, meeting_id, payload, request.headers)
        return JSONResponse(content=row)

    # --- DELETE /meetings/{meeting_id} → delete a PLANNED row (intent status only; an FSM row is
    # never deletable from here). Owner-scoped, ROW-id addressed. ---
    @router.delete("/meetings/{meeting_id}", status_code=204, dependencies=[Depends(require_person)])
    async def delete_planned_meeting(
        meeting_id: int,
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        receipt = await deletion.delete(user_id, meeting_id)
        if receipt["kind"] == "deferred":
            return JSONResponse(status_code=202, content=scheduled_body(meeting_id, bot=receipt["bot"]))
        return Response(status_code=204)

    # --- native-keyed PATCH/DELETE /meetings/{platform}/{native_meeting_id} (#579 C1) — the sealed
    # api.v1 mutate routes a 0.10 client (incl. the shipped dashboard) calls. Resolve (platform,
    # native) → the caller's newest OWNED row (or the one ?meeting_id= names), then the SAME row-id logic (which
    # refuses an FSM-owned row with 409). Unknown/unowned native → 404. Additive: the int routes are
    # unchanged. DELETE returns 200 + a small body (the sealed native-delete response), NOT the 204
    # the row-id route returns. ---
    @router.patch("/meetings/{platform}/{native_meeting_id}")
    async def patch_native_meeting(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        if meeting_id is None:
            meeting_id = await resolve_owned_native(store, user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        row = await patch_planned_row(store, redis, log_event, user_id, meeting_id, payload, request.headers)
        return JSONResponse(content=row)

    @router.delete("/meetings/{platform}/{native_meeting_id}", dependencies=[Depends(require_person)])
    async def delete_native_meeting(
        platform: str,
        native_meeting_id: str,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id, deleting=True)
        if meeting_id is None:
            meeting_id = await resolve_owned_native(store, user_id, platform, native_meeting_id)
        if meeting_id is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        receipt = await deletion.delete(user_id, meeting_id)
        if receipt["kind"] == "deferred":
            return JSONResponse(status_code=202, content={
                **scheduled_body(meeting_id, bot=receipt["bot"]),
                "platform": platform, "native_meeting_id": native_meeting_id})
        body = {
            "status": "deleted", "id": meeting_id,
            "platform": platform, "native_meeting_id": native_meeting_id,
        }
        if receipt["kind"] == "artifacts":
            body.update({
                "deleted": "completed_meeting_artifacts",
                "objects_deleted": receipt["objects_deleted"],
                "backup_residuals": "expire_under_deployment_retention_policy",
            })
        return JSONResponse(content=body)

    # --- PUT /meetings/{platform}/{native_meeting_id}/intent → set the USER-owned INTENT status.
    # The user dropdown is the source of truth for the pre-FSM states `idle` / `scheduled`. Writes
    # meetings.status to `idle`|`scheduled` ONLY; rejects (422) any FSM-owned value. For `scheduled`
    # with `at`, the ISO8601 time is stamped into meeting.data['scheduled_at'] (scheduler wiring is a
    # later track). A meeting that is not a plan (a bot owns it, or it ended) is 409. Owner-scoped. On a genuine change, publishes the flat frame to u:{user_id}:meetings.
    @router.put("/meetings/{platform}/{native_meeting_id}/intent")
    async def set_intent(
        platform: str,
        native_meeting_id: str,
        request: Request,
        x_user_id: Optional[str] = Header(default=None),
        meeting_id: Optional[int] = Query(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=422, detail="invalid JSON body")
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="body must be an object")
        intent = payload.get("intent")
        if not isinstance(intent, str) or not intent.strip():
            raise HTTPException(status_code=422, detail="'intent' is required")
        intent = intent.strip()
        if intent in _FSM_OWNED_STATUSES:
            raise HTTPException(
                status_code=422,
                detail=f"'{intent}' is FSM-owned and cannot be set as an intent",
            )
        if intent not in _INTENT_STATUSES:
            raise HTTPException(
                status_code=422,
                detail="'intent' must be one of: idle, scheduled",
            )
        # `at` is read only for `scheduled`: going idle clears the time whatever `at` says.
        scheduled_at = stored_planned_time(payload.get("at"), "at") if intent == "scheduled" else None
        if intent == "scheduled" and not scheduled_at:
            raise HTTPException(status_code=422, detail="'at' is required when intent is 'scheduled'")

        meeting_id = await selected_row(store, user_id, platform, native_meeting_id, meeting_id)
        result = await store.set_intent(
            user_id, platform, native_meeting_id, intent, scheduled_at=scheduled_at, meeting_id=meeting_id
        )
        if result is None:
            raise HTTPException(
                status_code=404,
                detail=f"Meeting not found for platform {platform} and ID {native_meeting_id}",
            )
        if result.get("error") == "conflict":
            ended = result.get("status") in ("completed", "failed")
            raise HTTPException(
                status_code=409,
                detail=("This meeting has ended. Plan a new one with POST /meetings." if ended else
                        "The bot is leaving this meeting." if result.get("status") == "stopping" else
                        "A bot is on this meeting. Stop it with "
                        f"DELETE /bots/{platform}/{native_meeting_id}."),
            )
        log_event(
            "meeting_intent_set", audience="user", span="meetings.intent.set",
            user_id=user_id, meeting_id=f"{platform}/{native_meeting_id}",
            fields={"intent": intent, "scheduled_at": result.get("scheduled_at"),
                    "changed": result.get("changed")},
        )
        # Echo over WS — but ONLY on a genuine change (idempotent PUT to the current state does NOT
        # re-publish, mirroring the FSM's no_op discipline so reconnect storms don't fan out).
        if result.get("changed"):
            await publish_user_meeting_status(
                redis,
                user_id=user_id,
                meeting_id=result.get("id"),
                native_id=native_meeting_id,
                status=intent,
                when=result.get("scheduled_at"),
                log_event=log_event,
            )
        return JSONResponse(content={
            "meeting_id": result.get("id"),
            "status": intent,
            "scheduled_at": result.get("scheduled_at"),
        })

    return router
