"""Writing "the user said stop" on a meeting row, and telling the operator's targets about it.

The flag is the durable record of the person's intent: the exit classifier reads it to name the ending a user
stop, and the calendar reads it so the occurrence is never sent a bot again.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from vexa_meeting_api.bots.lifecycle.occurrence import TERMINAL_STATUSES
from vexa_meeting_api.bots.lifecycle.stop.ports import StopRows
from vexa_meeting_api.bots.lifecycle.stop.teardown import reread
from vexa_meeting_api.bots.spawn.ports import STOP_REQUESTED_AT
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.tables.statuses import PRE_ACTIVE_STATUSES

_SENDS: set[asyncio.Task] = set()


async def mark_stop_requested(rows: StopRows, row: dict, system_webhook_sink: Any = None) -> dict:
    """Store the stop on one row, keyed by its latest session, and return the row as the write met it.

    The write holds only over the status it was decided on, checked under the row lock: a row that moved since
    it was read is read again, and one that has ended is left as it ended. A row with no session yet still gets
    the flag, by a plain data merge: it is the only evidence that the user said no.
    """
    stopped = {"stop_requested": True, STOP_REQUESTED_AT: datetime.now(timezone.utc).isoformat()}
    sessions = await rows.list_sessions(meeting_id=row["id"])
    while sessions:
        status = row.get("status")
        new_status = _status_after_stop(status)
        written = await rows.update_meeting_status(
            session_uid=sessions[-1], status=new_status, data=stopped, only_from=status)
        if written is not None:
            if new_status == "stopping" and status != "stopping":
                _announce_stopping(system_webhook_sink, row, sessions[-1], status)
            return row
        fresh = await reread(rows, row)
        if fresh.get("status") == status:
            break       # not a move: the row or its session is gone
        row = fresh
        if row.get("status") in TERMINAL_STATUSES:
            return row
    merge = getattr(rows, "merge_meeting_data", None)
    if merge is not None:
        await merge(row["id"], stopped, quiet=True)
    return row


def _status_after_stop(status: Any) -> Any:
    """`stopping` for a bot in the meeting; the same status for one that has not reached it.

    `stopping` means "a live bot is asked to leave", and every later reader takes it as proof the bot was in.
    Written over a waiting room, it would turn a bot nobody admitted into a completed meeting with no transcript.
    """
    return status if status in PRE_ACTIVE_STATUSES else "stopping"


def _announce_stopping(sink: Any, row: dict, session_uid: str, old_status: Any) -> None:
    """Send meeting.status_change -> stopping to the operator's targets on a task of its own. The stop has
    already happened: no fault here reaches it."""
    if sink is None or not hasattr(sink, "takes"):
        return
    try:
        from vexa_meeting_api.bots.lifecycle.status_webhook import build_system_status_envelope
        from vexa_meeting_api.events.webhooks import deliver_pre_active, track_send

        meeting = {key: _iso(row.get(key)) for key in (
            "id", "user_id", "platform", "native_meeting_id", "start_time", "end_time", "created_at")}
        meeting["data"] = row.get("data") if isinstance(row.get("data"), dict) else {}
        envelope = build_system_status_envelope(
            meeting, connection_id=session_uid, new_status="stopping", old_status=old_status,
            transition_source="user_stop")
        if not sink.takes(envelope):
            return
        task = asyncio.ensure_future(deliver_pre_active(
            sink, envelope, label=f"meeting:{row.get('id')}", meeting_id=row.get("id"), span="bots.stop"))
        _SENDS.add(task)
        task.add_done_callback(_SENDS.discard)
        track_send(task)
    except Exception as e:  # noqa: BLE001 — the stop already happened; announcing it is best-effort
        try:
            log_event("meeting_stopping_announce_failed", audience="system", level="warning", span="bots.stop",
                      meeting_id=row.get("id"), fields={"status": "stopping", "error_type": type(e).__name__})
        except Exception:  # noqa: BLE001
            pass


def _iso(value: Any) -> Any:
    return value.isoformat().replace("+00:00", "Z") if isinstance(value, datetime) else value
