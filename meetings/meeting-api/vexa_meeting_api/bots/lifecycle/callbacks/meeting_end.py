"""What is settled once, when a meeting reaches `completed` or `failed`.

The steps run in this order. One that fails is logged and passed over: the meeting has ended whether or not
its clean-up worked.
"""
from __future__ import annotations

import asyncio
from typing import Any

from vexa_meeting_api.bots.lifecycle.callbacks.meeting_row import write_record
from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.provenance import build_service_provenance, partial_outcome_enabled
from vexa_meeting_api.bots.lifecycle.sink import StatusChange
from vexa_meeting_api.bots.spawn.ports import WORKLOAD_LEFT
from vexa_meeting_api.machinery.infra.logs import fault_name, log_event

#: How long the parts of a raw copy may take of a meeting's end.
TAPE_END_S = 10.0


async def close_meeting(parts: CallbackParts, change: StatusChange, row: dict) -> dict:
    """Run every step; returns the meeting row as they left it."""
    # First, on the row as this end wrote it: from here the meeting can be continued, and the row is the new run's.
    row = await _forget_source(parts, change, row)
    row = await _flush_transcript(parts, change, row)
    await _drop_voice_note_stream(parts, row)
    await _end_call_room(parts, row)
    await _revoke_bot_redis_user(parts, change, row)
    row = await _stamp_service_provenance(parts, change, row)
    row = await _settle_bot_account(parts, change, row)
    await _settle_tape(parts, change, row)
    # The last of the writes: one that came after it could put back what a delete removed.
    await _delete_if_asked(parts, row)
    return row


async def _flush_transcript(parts: CallbackParts, change: StatusChange, row: dict) -> dict:
    """Write the live segments to the database now and record how many there are. The periodic writer is the
    retry path; until it settles the row, the row says `transcript_finalize_failed`."""
    if parts.transcript_finalizer is None:
        return row
    data = change.record.data
    try:
        segments = await parts.transcript_finalizer(row["id"])
        if not isinstance(segments, int) or segments < 0:
            return row
        # Only the new fields: the row may have changed since the end was stored, and the store merges.
        found = {"segments_captured": segments}
        if _data_of(row).get("transcript_finalize_failed") and partial_outcome_enabled():
            # A continued meeting's earlier run failed here. The store merges, so the flag is written false.
            found["transcript_finalize_failed"] = False
        data.update(found)
        return _taken(await _write_ended(parts, change, found), row)
    except Exception as e:  # noqa: BLE001
        meeting_id = row["id"]
        data = change.record.data
        data["transcript_finalize_failed"] = True
        try:
            row = _taken(await _write_ended(parts, change, {"transcript_finalize_failed": True}), row)
        except Exception:  # noqa: BLE001  the failure logged below is the one that matters
            pass
        _warn("transcript_finalize_failed", meeting_id=meeting_id, error=fault_name(e))
        return row


async def _drop_voice_note_stream(parts: CallbackParts, row: dict) -> None:
    """A voice note's audio has been read by now. The stream also expires by itself."""
    if parts.voice_note_drop is None or row.get("platform") != "voice_note":
        return
    try:
        await parts.voice_note_drop(row["id"])
    except Exception as e:  # noqa: BLE001
        _warn("voice_note_stream_drop_failed", error=type(e).__name__)


async def _end_call_room(parts: CallbackParts, row: dict) -> None:
    """Mark a call's room ended, so the next start in the same chat makes a new meeting and does not join a
    room where nobody listens."""
    if parts.call_ended is None or row.get("platform") != "vexa_call":
        return
    try:
        await parts.call_ended(row)
    except Exception as e:  # noqa: BLE001
        _warn("call_room_end_failed", error=type(e).__name__)


async def _revoke_bot_redis_user(parts: CallbackParts, change: StatusChange, row: dict) -> None:
    """Remove the Redis user the bot connected as. Not while its workload may still run: a running bot does
    not leave because its user is gone, and the runtime's `destroyed` removes it then."""
    if parts.bot_redis is None or (row.get("data") or {}).get(WORKLOAD_LEFT):
        return
    try:
        await parts.bot_redis.revoke(change.record.connection_id)
    except Exception as e:  # noqa: BLE001
        _warn("bot_redis_revoke_failed", error=type(e).__name__)


async def _stamp_service_provenance(parts: CallbackParts, change: StatusChange, row: dict) -> dict:
    """Add `data.service_provenance`. When the write fails the returned row still has it, so the webhooks do."""
    data = dict(row.get("data") or {})
    provenance = build_service_provenance({**row, "data": data})
    if provenance is None:
        return row
    data["service_provenance"] = provenance
    stamped = {**row, "data": data}
    try:
        # Only the new field: the row may have changed since it was read, and the store merges.
        return _taken(await _write_ended(parts, change, {"service_provenance": provenance}), stamped)
    except Exception as e:  # noqa: BLE001
        _warn("service_provenance_persist_failed", meeting_id=stamped.get("id"), error=fault_name(e))
        return stamped


async def _settle_bot_account(parts: CallbackParts, change: StatusChange, row: dict) -> dict:
    """A bot that joined as a saved bot account may have found it signed out: merge what the accounts say, so
    the meeting names the remedy."""
    if parts.bot_account_terminal is None:
        return row
    reason = change.record.completion_reason
    try:
        patch = await parts.bot_account_terminal(row, reason.value if reason else None)
        if not patch:
            return row
        data = {**(row.get("data") or {}), **patch}
        return _taken(await _write_ended(parts, change, patch), {**row, "data": data})
    except Exception as e:  # noqa: BLE001
        _warn("bot_account_terminal_failed", meeting_id=row.get("id"), error=type(e).__name__)
        return row


async def _forget_source(parts: CallbackParts, change: StatusChange, row: dict) -> dict:
    """An official source hears that this run of its meeting is over. A row without one is left as it is."""
    if parts.source_ended is None:
        return row
    try:
        return await parts.source_ended(row, change.record.connection_id)
    except Exception as e:  # noqa: BLE001
        _warn("source_end_failed", meeting_id=row.get("id"), error=type(e).__name__)
        return row


async def _settle_tape(parts: CallbackParts, change: StatusChange, row: dict) -> None:
    """The parts of its raw copy that a bot sent during the meeting go when the meeting said no, and are marked when
    the run ended with a fault. After the transcript is written: whether there are words decides the mark."""
    if parts.tape_ended is None:
        return
    try:
        # A store that hangs must not hold the end of the meeting up; the janitor does what is left.
        async with asyncio.timeout(TAPE_END_S):
            await parts.tape_ended(row, change.record.connection_id, change.record.reason)
    except Exception as e:  # noqa: BLE001
        _warn("signal_tape_end_failed", meeting_id=row.get("id"), error=type(e).__name__)


async def _delete_if_asked(parts: CallbackParts, row: dict) -> None:
    """The person deleted this meeting while its bot was in it: that delete waited for the end, and runs now.
    It does nothing for any other meeting."""
    if parts.meeting_ended is None:
        return
    try:
        await parts.meeting_ended(row.get("user_id"), row["id"])
    except Exception as e:  # noqa: BLE001
        _warn("meeting_delete_on_end_failed", meeting_id=row.get("id"), error=type(e).__name__)


async def _write_ended(parts: CallbackParts, change: StatusChange, data: dict) -> Any:
    """Merge `data` into the row while it still has the end this run gave it. The owner may continue the meeting
    during these steps: the row is then the next run's, and a write would end that run."""
    ended = change.record.status.value
    return await write_record(parts, change, data, only_over=lambda status: status == ended)


def _data_of(row: dict) -> dict:
    return row["data"] if isinstance(row.get("data"), dict) else {}


def _taken(written: Any, otherwise: dict) -> dict:
    """The row the store answered, or `otherwise` when it answered none."""
    return written if isinstance(written, dict) else otherwise


def _warn(event: str, **fields: Any) -> None:
    log_event(event, audience="system", level="warning", span="lifecycle.callback", fields=fields)
