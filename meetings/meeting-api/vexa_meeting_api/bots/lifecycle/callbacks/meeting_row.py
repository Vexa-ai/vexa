"""The one call that writes a bot's record to its meeting row."""
from __future__ import annotations

from typing import Any

from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.sink import StatusChange


async def write_record(parts: CallbackParts, change: StatusChange, data: dict) -> Any:
    """Write the record's status, reason and stage, and merge `data`. The row, or None when no row has this
    session. Raises what the store raises."""
    rec = change.record
    return await parts.meetings.update_meeting_status(
        session_uid=rec.connection_id,
        status=rec.status.value,
        completion_reason=rec.completion_reason.value if rec.completion_reason else None,
        failure_stage=rec.failure_stage.value if rec.failure_stage else None,
        data=data,
    )
