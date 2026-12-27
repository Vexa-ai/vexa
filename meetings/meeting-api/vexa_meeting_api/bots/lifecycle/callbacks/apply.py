"""The one entry every status change goes through: check, advance, persist, close, announce.

Both doors, and every sweep that ends a meeting, come here. The check and the advance can refuse the event, and
a meeting store that cannot be reached asks for it again. Everything after the write is best-effort and logged: a
bot's callback must not fail on a side effect.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Any, Optional

import jsonschema

from vexa_meeting_api.bots.hot import autostop
from vexa_meeting_api.bots.lifecycle.callbacks.announce import announce
from vexa_meeting_api.bots.lifecycle.callbacks.meeting_end import close_meeting
from vexa_meeting_api.bots.lifecycle.callbacks.meeting_row import write_record
from vexa_meeting_api.bots.lifecycle.callbacks.ports import CallbackParts
from vexa_meeting_api.bots.lifecycle.receiver import conforms
from vexa_meeting_api.bots.lifecycle.record import MeetingRecord
from vexa_meeting_api.bots.lifecycle.sink import StatusChange
from vexa_meeting_api.bots.lifecycle.status import IllegalTransition, TransitionSource, moves_row_forward
from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope
from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.machinery.infra.logs import fault_name, log_event
from vexa_meeting_api.meeting.record.retained_context import with_sanitized_context

SPAN = "lifecycle.callback"


async def apply_lifecycle_event(
    parts: CallbackParts,
    body: dict,
    *,
    transition_source: TransitionSource = TransitionSource.BOT_CALLBACK,
    force_terminal_on_destroy: bool = False,
) -> tuple[int, dict]:
    """Apply one lifecycle.v1 event and run everything that follows from it. Answers a status and a body:

    200 `accepted`; 200 `ignored` for a bot that is no longer its meeting's newest; 422 for a body that breaks
    the contract; 409 for a move the state machine does not allow; 503 when the move could not be stored, so
    the sender sends it again. `force_terminal_on_destroy` lets a
    workload the runtime confirmed gone end its meeting from any status that is not an end.
    """
    body = with_sanitized_context(body)
    violation = schema_violation(body)
    if violation is not None:
        return 422, violation
    if await _superseded(parts, body):
        return 200, {"status": "ignored", "detail": "a newer bot runs this meeting"}

    await _restore_record(parts, body)
    try:
        change = _unstored_again(await _advance(parts, body, transition_source, force_terminal_on_destroy))
        # Made before the record grows by what closing the meeting adds to it.
        status_change = None if change.no_op else build_status_change_envelope(change)
        row, ahead = (None, None) if change.no_op else await _persist(parts, change)
        if ahead is not None:
            change = _take_row(parts, body, change, ahead, transition_source, force_terminal_on_destroy)
    except IllegalTransition as refused:
        return 409, illegal(refused)
    except _NotStored:
        return 503, {"status": "error", "detail": "the status could not be stored; send it again"}

    if change.no_op:
        # A repeat (the bot sends its end up to three times) is acknowledged and sends nothing twice.
        await _keep_first_audio_report(parts, change)
    else:
        parts.recent.status_change.append(status_change)
        if row is not None:
            metrics.bot_status_changed(row.get("platform"), change.old_status, change.record.status,
                                       row.get("created_at"), change.record.failure_stage)
            if change.record.is_terminal and row.get("id") is not None:
                row = await close_meeting(parts, change, row)
        await announce(parts, change, status_change, row)

    log_advanced(change)
    if change.record.is_terminal:
        parts.sink.store.forget(change.record.connection_id)
    return 200, accepted(change)


def schema_violation(body: Any) -> Optional[dict]:
    """The 422 body when `body` is not a lifecycle.v1 LifecycleEvent, logged; None when it is one."""
    try:
        conforms(body, "LifecycleEvent")
    except jsonschema.ValidationError as e:
        log_event("lifecycle_event_rejected", audience="system", level="warning", span=SPAN,
                  fields={"reason": "schema_violation", "detail": e.message})
        return {"status": "error", "detail": f"lifecycle.v1 schema violation: {e.message}"}
    return None


async def _superseded(parts: CallbackParts, body: dict) -> bool:
    """A meeting follows its newest bot only: the run before a continued, claimed or respawned one may still
    report. Applied, its `active` would count for the new launch and its end would end the new run. A check
    that fails lets the event through."""
    newest = getattr(parts.meetings, "is_newest_session", None)
    connection_id = body.get("connection_id")
    if not connection_id or newest is None:
        return False
    try:
        is_newest = await newest(session_uid=connection_id)
    except Exception as e:  # noqa: BLE001
        _warn("lifecycle_newest_check_failed", error=fault_name(e))
        return False
    if is_newest is not False:
        return False
    log_event("lifecycle_event_superseded", audience="system", span=SPAN, fields={"status": body.get("status")})
    return True


async def _restore_record(parts: CallbackParts, body: dict) -> None:
    """Seed the in-memory record from the meeting row before the event is applied.

    The store is empty after a restart, and an end on an empty record would be refused. The row is read again for
    a record this process has: a stop is written to the row and never passes here, and another replica may have
    stored moves this one never saw. Without them this event would write a trail over theirs that misses them, and
    a bot that waited or was in the meeting would end as one that was still joining. The row takes the record's
    place only when it has moves the record misses: a move whose write failed stands in the record alone.
    """
    connection_id = body.get("connection_id")
    if not connection_id:
        return
    known = parts.sink.store.get(connection_id)
    stored = await _stored_state(parts, connection_id, "lifecycle_rehydrate_failed")
    if stored:
        parts.sink.store.rehydrate(connection_id, stored.get("status"), stored.get("data"),
                                   replace_stale=known is not None and _row_has_more(known, stored))


def _row_has_more(record: MeetingRecord, stored: dict) -> bool:
    """Has another replica stored a move that this replica's record misses? Told by the length of the trail, not
    by the status: a run may wait, ask for help and wait again."""
    trail = (stored.get("data") or {}).get("status_transition")
    return record.unstored is None and isinstance(trail, list) and len(trail) > len(record.status_transition)


async def _advance(parts: CallbackParts, body: dict, source: TransitionSource, force: bool) -> StatusChange:
    """Ask the sink for the move. On a refusal, take the row over the local record once and ask again.

    Each replica has its own record, so one that saw `joining` can get `completed` after another stored
    `active`. The row is read only after a refusal: a read that lags must not take a live record back.
    """
    def ask() -> StatusChange:
        return parts.sink.apply_change(body, transition_source=source, force_terminal_on_destroy=force)

    try:
        return ask()
    except IllegalTransition:
        connection_id = body.get("connection_id")
        stored = await _stored_state(parts, connection_id, "lifecycle_refresh_failed") if connection_id else None
        if not stored:
            raise
        parts.sink.store.rehydrate(connection_id, stored.get("status"), stored.get("data"), replace_stale=True)
        return ask()


async def _stored_state(parts: CallbackParts, connection_id: str, failed_event: str) -> Optional[dict]:
    try:
        return await parts.meetings.get_lifecycle_state_by_session(session_uid=connection_id)
    except Exception as e:  # noqa: BLE001
        _warn(failed_event, error=fault_name(e))
        return None


async def _persist(parts: CallbackParts, change: StatusChange) -> tuple[Optional[dict], Optional[dict]]:
    """Write the move to the meeting row, unless the row is at or past it: `(the row written, the state of a
    row that is ahead)`. Both None when no row has this session, or when the store refused the write: the same
    write would be refused again. A store that could not be reached raises `_NotStored` and marks the record,
    so the sender's repeat of the event writes the move again.

    The row decides, under its lock: this replica's record may be behind what another one has stored.
    """
    def forward(status: Optional[str]) -> bool:
        return moves_row_forward(status, change.new_status)

    try:
        row = await write_record(parts, change, change.record.data, only_over=forward)
    except ConnectionError as e:
        _warn("lifecycle_persist_failed", error=str(e))
        change.record.unstored = (change.old_status, change.new_status)
        raise _NotStored() from e
    except Exception as e:  # noqa: BLE001
        _warn("lifecycle_persist_failed", error=fault_name(e))
        change.record.unstored = None
        return None, None
    change.record.unstored = None
    if isinstance(row, dict):
        return row, None
    stored = await _stored_state(parts, change.record.connection_id, "lifecycle_refresh_failed")
    return None, (stored if stored and not forward(stored.get("status")) else None)


def _take_row(parts: CallbackParts, body: dict, refused: StatusChange, stored: dict, source: TransitionSource,
              force: bool) -> StatusChange:
    """Put the row's state in place of the record it refused, and ask the sink again: a repeat when the row is
    at that status already, `IllegalTransition` when it is past it."""
    log_event("lifecycle_event_behind_row", audience="system", level="warning", span=SPAN,
              fields={"status": refused.new_status.value, "row_status": stored.get("status")})
    parts.sink.store.restart_from_row(refused.record.connection_id, stored.get("status"), stored.get("data"))
    return parts.sink.apply_change(body, transition_source=source, force_terminal_on_destroy=force)


async def _keep_first_audio_report(parts: CallbackParts, change: StatusChange) -> None:
    """A repeated `active` that brought a hot launch's first audio: write that report and nothing else, only
    while the row is still `active`. Off unless VEXA_BOT_HOT_AUDIO_WITHIN_S is set."""
    rec = change.record
    if not change.hot_report or rec.bot_hot_ran is None or autostop.AUDIO_LIVE_MS is None:
        return
    try:
        await parts.meetings.update_meeting_status(
            session_uid=rec.connection_id, status="active",
            data={"bot_hot_ran": {**rec.bot_hot_ran, "joined": True}}, only_from="active")
    except Exception as e:  # noqa: BLE001
        _warn("bot_hot_audio_persist_failed", error=fault_name(e))


def _unstored_again(change: StatusChange) -> StatusChange:
    """A repeat of a move whose write failed is that move again."""
    unstored = change.record.unstored
    if change.no_op and unstored is not None and unstored[1] == change.new_status:
        return replace(change, old_status=unstored[0], no_op=False, hot_report=False)
    return change


class _NotStored(Exception):
    """The move was not written to the meeting row."""


def illegal(refused: IllegalTransition) -> dict:
    """The 409 body."""
    return {
        "status": "error",
        "detail": str(refused),
        "connection_id": refused.connection_id,
        "from": refused.frm.value if refused.frm is not None else None,
        "to": refused.to.value,
    }


def accepted(change: StatusChange) -> dict:
    """The 200 body: the record as it is after the event."""
    rec = change.record
    return {
        "status": "accepted",
        "connection_id": rec.connection_id,
        "meeting_status": rec.status.value if rec.status else None,
        "completion_reason": rec.completion_reason.value if rec.completion_reason else None,
        "failure_stage": rec.failure_stage.value if rec.failure_stage else None,
        "transition_source": change.transition_source.value,
        "status_transition": rec.status_transition,
        "data": rec.data,
    }


def log_advanced(change: StatusChange) -> None:
    """The line on the user's timeline. A repeat is logged too."""
    status = change.record.status
    log_event("meeting_lifecycle_advanced", audience="user", span=SPAN, meeting_id=change.record.connection_id,
              fields={"meeting_status": status.value if status else None})


def _warn(event: str, **fields: Any) -> None:
    log_event(event, audience="system", level="warning", span=SPAN, fields=fields)
