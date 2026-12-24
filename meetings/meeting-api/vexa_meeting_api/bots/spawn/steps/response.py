"""The meeting as the caller gets it back: api.v1 MeetingResponse."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.logs import log_event


async def started_response(repo: MeetingRepo, ask: SpawnRequest, row: dict, *, continued: bool,
                           minutes_left: Optional[int] = None) -> dict:
    """The meeting whose bot was started, with every session that ran on it. ``data.minutes_left`` is there
    when the service authority stated it: the minutes the account may still use, shared by all its running
    bots. It is true at the start only, so it is answered here and kept nowhere. A room's bot is paid for by
    somebody else than who asked, and the payer's money is not told to the room."""
    sessions = await repo.list_sessions(meeting_id=row["id"])
    log_event(
        "bot_join_requested", audience="user", span="bots.create",
        user_id=ask.user_id, meeting_id=f"{ask.platform}/{ask.native_meeting_id}",
        fields={
            "platform": ask.platform, "status": row.get("status", "requested"),
            "continued": continued, "session_count": len(sessions),
            "respawn": ask.respawn_of is not None,
        },
    )
    response = meeting_response(row, sessions=sessions)
    if minutes_left is not None and ask.room_principal is None:
        response["data"]["minutes_left"] = minutes_left
    return response


def meeting_response(row: dict, *, sessions: Optional[list] = None) -> dict:
    """Shape a meeting row into an ``api.v1`` MeetingResponse-conforming dict (required:
    id, user_id, status, bot_container_id, start_time, end_time, created_at, updated_at).

    P3c — when ``sessions`` is supplied, the response also lists the meeting's ``session_uid``s
    (the N bots that ran against this meeting row). This rides in ``data.sessions`` (the api.v1
    ``data`` field is an open object — see the contract note in the folder's README) so the
    SEALED ``MeetingResponse`` schema is honoured without an edit; a public typed ``sessions``
    field would need a ``vN+1`` (flagged).

    ``data`` goes through ``meeting.record.projection.project_response_data`` — the ONE response-edge
    projection every other meeting-serving route already uses (``GET /meetings``,
    ``GET /meetings/{id}``, the transcript reads, the PATCH echo). This route was the one that did
    not, and the spawn it answers is the very request that WRITES the webhook signing secret onto
    the row three hundred lines below: ``POST /bots`` handed the caller's own
    ``data.webhook_secret`` straight back in clear (found in production through the MCP's
    ``request_meeting_bot`` result, 2026-09-05, fr_2261a6306224c6f8).

    ``viewer_is_owner=True`` because a spawn response is only ever served to the spawner — the row
    was created or reused under their ``user_id`` — so the v0.10 contract's ``webhook_url`` /
    ``webhook_events`` still ride back, exactly as they do on ``GET /meetings``. What goes is tier
    1: the signing secret, the share grants, the session userdata path, and anything else
    credential-SHAPED, which is dropped on name shape before anyone has thought to name it."""
    from vexa_meeting_api.meeting.record.projection import project_response_data

    data = project_response_data(row.get("data"), viewer_is_owner=True)
    if sessions is not None:
        data["sessions"] = list(sessions)
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "platform": row.get("platform"),
        "native_meeting_id": row.get("native_meeting_id") or row.get("platform_specific_id"),
        "constructed_meeting_url": data.get("constructed_meeting_url"),
        "status": row.get("status", "requested"),
        "bot_container_id": row.get("bot_container_id"),
        "start_time": row.get("start_time"),
        "end_time": row.get("end_time"),
        "completion_reason": data.get("completion_reason"),
        "failure_stage": data.get("failure_stage"),
        "data": data,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }
