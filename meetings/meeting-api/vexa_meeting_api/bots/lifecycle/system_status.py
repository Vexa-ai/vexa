"""Status writes outside the lifecycle FSM, told to the operator's system targets: every status.

``repo.fail_meeting`` fails a row by id on six paths that never pass through the FSM (a workload dead on
arrival, a spawn fenced by a stop, a planned row cancelled, a stop between pods, a respawn that gave up).
``announce_failures`` wraps the meeting repo so each of those also sends ``meeting.status_change`` ->
``failed`` to the named system targets, on its own task, never failing or delaying the caller. Every other
repo call passes through unchanged, but for a start that ends its account's old requested rows for the room
(``ended_stale``): each of those is told too.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional

from vexa_meeting_api.doors.outbound.runtime_fault import safe_row_data


def _iso(v: Any) -> Any:
    return v.isoformat().replace("+00:00", "Z") if isinstance(v, datetime) else v


class _AnnouncingRepo:
    def __init__(self, repo: Any, sink: Any):
        self._repo, self._sink = repo, sink

    def __getattr__(self, name: str) -> Any:
        return getattr(self._repo, name)

    async def fail_meeting(self, **kwargs: Any) -> Any:
        before = None
        try:
            get = getattr(self._repo, "get_meeting", None)
            if get is not None and kwargs.get("meeting_id") is not None:
                before = await get(kwargs["meeting_id"])
        except Exception:  # noqa: BLE001 — the old status is a nicety
            before = None
        row = await self._repo.fail_meeting(**kwargs)
        if isinstance(row, dict) and row.get("status") == "failed":
            await self._announce(row, (before or {}).get("status") if isinstance(before, dict) else None)
        return row

    async def create_meeting_guarded(self, **kwargs: Any) -> Any:
        return await self._announce_ended(await self._repo.create_meeting_guarded(**kwargs))

    async def reopen_meeting(self, **kwargs: Any) -> Any:
        return await self._announce_ended(await self._repo.reopen_meeting(**kwargs))

    async def _announce_ended(self, started: Any) -> Any:
        for row in (started.get("ended_stale") or ()) if isinstance(started, dict) else ():
            await self._announce(row, "requested")
        return started

    async def _announce(self, row: dict, old_status: Any) -> None:
        try:
            from vexa_meeting_api.events.webhooks import deliver_pre_active, track_send
            from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope

            if old_status == "failed":
                return
            sessions = []
            try:
                sessions = await self._repo.list_sessions(meeting_id=row["id"])
            except Exception:  # noqa: BLE001
                sessions = []
            connection = sessions[-1] if sessions else f"meeting:{row.get('id')}"
            data = safe_row_data(row["data"]) if isinstance(row.get("data"), dict) else {}
            meeting = {k: _iso(row.get(k)) for k in (
                "id", "user_id", "platform", "native_meeting_id", "start_time", "end_time", "created_at")}
            meeting["completion_reason"] = data.get("completion_reason")
            meeting["failure_stage"] = data.get("failure_stage")
            meeting["data"] = data
            envelope = build_system_status_envelope(
                meeting, connection_id=connection, new_status="failed",
                old_status=old_status if isinstance(old_status, str) else None,
                transition_source="fail_meeting")
            if not self._sink.takes(envelope):
                return
            track_send(asyncio.ensure_future(deliver_pre_active(
                self._sink, envelope, label=f"meeting:{row.get('id')}", meeting_id=row.get("id"),
                span="meetings.fail")))
        except Exception:  # noqa: BLE001 — the row is failed; announcing it is best-effort
            pass


_DELETED_SENDS: set = set()


def announce_deleted(sink: Any, row: Optional[dict], *, user_id: int, meeting_id: int) -> None:
    """meeting.status_change -> deleted to the named system targets, on its own task
    (a deleted meeting tells the targets, so it leaves the owner's list). Called once a delete has COMPLETED
    (a finished meeting's artifacts erased, a planned row removed, or a deferred delete finished at the
    bot's end). The delete never waits for it; any fault is contained here, and a send the target refuses
    is retried from its own queue. ``row`` is the owner's row read before the delete (None when that read
    failed: id and user_id still name the meeting). The event id is stable per meeting, so a repeat
    delete (idempotent, 204 again) presents the same event and the receiver dedupes it."""
    if sink is None or not hasattr(sink, "takes"):
        return
    try:
        from vexa_meeting_api.events.webhooks import deliver_pre_active, track_send
        from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope

        src = row if isinstance(row, dict) else {}
        meeting = {k: _iso(src.get(k)) for k in (
            "platform", "native_meeting_id", "start_time", "end_time", "created_at")}
        meeting["id"] = meeting_id
        meeting["user_id"] = user_id
        meeting["data"] = src.get("data") if isinstance(src.get("data"), dict) else {}
        old = src.get("status")
        envelope = build_system_status_envelope(
            meeting, connection_id=f"meeting:{meeting_id}", new_status="deleted",
            old_status=old if isinstance(old, str) else None, transition_source="user_delete")
        if not sink.takes(envelope):
            return
        task = asyncio.ensure_future(deliver_pre_active(
            sink, envelope, label=f"meeting:{meeting_id}", meeting_id=meeting_id,
            span="meetings.delete"))
        _DELETED_SENDS.add(task)
        task.add_done_callback(_DELETED_SENDS.discard)
        track_send(task)
    except Exception as e:  # noqa: BLE001 — the delete already happened; announcing it is best-effort
        try:
            from vexa_meeting_api.machinery.infra.logs import log_event
            log_event("meeting_deleted_announce_failed", audience="system", level="warning",
                      span="meetings.delete", meeting_id=meeting_id, fields={"error_type": type(e).__name__})
        except Exception:  # noqa: BLE001
            pass


def announce_failures(repo: Any, sink: Any) -> Any:
    """The repo, wrapped when a system sink that takes status_change is configured; else the repo."""
    if repo is None or sink is None or not hasattr(sink, "takes") or isinstance(repo, _AnnouncingRepo):
        return repo
    return _AnnouncingRepo(repo, sink)
