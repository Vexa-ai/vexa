"""Apply one lifecycle.v1 event to a meeting's record and return what changed.

The sink owns the move and nothing else: no database, no webhook, no HTTP. The event is
already checked against the lifecycle.v1 schema by the caller (receiver.conforms).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from vexa_meeting_api.bots.hot import sanitize_report
from vexa_meeting_api.bots.lifecycle.join_evidence import evidence_from_event
from vexa_meeting_api.bots.lifecycle.record import (
    MeetingRecord,
    MeetingStore,
    failure_stage_for,
    reached_lobby,
    trim_bot_logs,
)
from vexa_meeting_api.bots.lifecycle.status import (
    CHAT_NOT_READABLE,
    PRE_ACTIVE,
    TERMINAL,
    BotStatus,
    CompletionReason,
    FailureStage,
    IllegalTransition,
    TransitionSource,
    can_transition,
    dominant_completion_reason,
    unasked_stop,
)
from vexa_meeting_api.bots.lifecycle.recording_fault import sanitize_recording_fault
from vexa_meeting_api.bots.lifecycle.audio_levels import sanitize_audio_levels
from vexa_meeting_api.bots.lifecycle.runtime_time import RUNTIME_TIMESTAMP, zoned_time
from vexa_meeting_api.bots.lifecycle.transcript_gaps import count_transcript_gaps, sanitize_transcript_gaps
from vexa_meeting_api.doors.outbound.stored_text import safe_text
from vexa_meeting_api.meeting.record.retained_context import sanitize_retained_context


@dataclass
class StatusChange:
    """The result of one applied event; carries the `meeting.status_change` webhook body."""

    record: MeetingRecord
    old_status: Optional[BotStatus]
    new_status: BotStatus
    reason: Optional[str]
    transition_source: TransitionSource
    # The event repeated the status the record already had: nothing moved.
    no_op: bool = False
    # A repeated `active` that brought the bot's first hot-audio report.
    hot_report: bool = False

    def to_webhook_payload(self) -> Dict[str, Any]:
        """`{old_status, new_status, reason, transition_source}`, the reason masked for leaving."""
        return {
            "old_status": self.old_status.value if self.old_status is not None else None,
            "new_status": self.new_status.value,
            "reason": safe_text(self.reason),
            "transition_source": self.transition_source.value,
        }


class LifecycleSink:
    """Looks up the record of `event["connection_id"]`, checks the move, advances or refuses."""

    def __init__(self, store: Optional[MeetingStore] = None):
        # `is None`, not truthiness: an empty store is falsy and would be swapped for another.
        self.store = store if store is not None else MeetingStore()

    def apply(self, event: Dict[str, Any]) -> MeetingRecord:
        """Advance the record and return it. `apply_change` returns the change itself."""
        return self.apply_change(event).record

    def apply_change(
        self,
        event: Dict[str, Any],
        *,
        transition_source: TransitionSource = TransitionSource.BOT_CALLBACK,
        force_terminal_on_destroy: bool = False,
    ) -> StatusChange:
        """Advance the record for `event`, or raise `IllegalTransition`.

        `force_terminal_on_destroy` lets a terminal status land from any non-terminal one. It is
        set only when the runtime confirmed the workload is gone; a terminal record is still
        never reopened, and a repeat of the same status is still a no-op.
        """
        to = BotStatus(event["status"])
        rec = self.store.get_or_create(event["connection_id"])

        if rec.status == to:
            return self._repeat(rec, event, to, transition_source)
        if rec.is_terminal:
            raise IllegalTransition(rec.connection_id, rec.status, to)
        forced = force_terminal_on_destroy and to in TERMINAL
        if not forced and not can_transition(rec.status, to):
            raise IllegalTransition(rec.connection_id, rec.status, to)

        frm = rec.status
        self._take_run_facts(rec, event, frm, to)
        if to in TERMINAL:
            self._attribute_end(rec, event, frm, to)
            self._keep_forensics(rec, event)
        rec.status = to
        rec.bot_hot_joined = rec.bot_hot_joined or to is BotStatus.ACTIVE
        rec.history.append(to)
        rec.last_transition_source = transition_source
        rec.status_transition.append(self._trail_entry(rec, event, frm, to, transition_source))
        return StatusChange(
            record=rec, old_status=frm, new_status=to,
            reason=rec.reason, transition_source=transition_source,
        )

    def _repeat(
        self, rec: MeetingRecord, event: Dict[str, Any], to: BotStatus, source: TransitionSource
    ) -> StatusChange:
        """A repeated status moves nothing. A repeated `active` may carry the first audio report."""
        hot_report = False
        if to is BotStatus.ACTIVE and event.get("bot_hot") is not None:
            report = sanitize_report(event["bot_hot"])
            if (report and isinstance(report.get("audio_ms"), int)
                    and not isinstance((rec.bot_hot_ran or {}).get("audio_ms"), int)):
                rec.bot_hot_ran = report
                hot_report = True
        return StatusChange(
            record=rec, old_status=rec.status, new_status=to,
            reason=rec.reason, transition_source=source, no_op=True, hot_report=hot_report,
        )

    def _take_run_facts(
        self, rec: MeetingRecord, event: Dict[str, Any], frm: Optional[BotStatus], to: BotStatus
    ) -> None:
        """Copy container id, reason, exit code, error details and the hot report from the event."""
        if event.get("container_id"):
            rec.container_id = event["container_id"]
        if event.get("reason") is not None:
            rec.reason = event["reason"]
        elif frm is BotStatus.NEEDS_HELP and to is BotStatus.AWAITING_ADMISSION:
            rec.reason = None  # why it asked for help is on that move, and is not why it waits now
        if event.get("exit_code") is not None:
            rec.exit_code = event["exit_code"]
        if event.get("error_details") is not None:
            rec.error_details = str(event["error_details"])
        if event.get("bot_hot") is not None:
            rec.bot_hot_ran = sanitize_report(event["bot_hot"]) or rec.bot_hot_ran

    def _attribute_end(
        self, rec: MeetingRecord, event: Dict[str, Any], frm: Optional[BotStatus], to: BotStatus
    ) -> None:
        """Record why the run ended; on `failed`, also the stage reached and the join evidence."""
        if to is BotStatus.COMPLETED:
            rec.completion_reason = self._terminal_reason(rec, event)
            return
        pre_active = frm in PRE_ACTIVE
        rec.failure_stage = failure_stage_for(rec, frm)
        rec.completion_reason = self._terminal_reason(rec, event, pre_active=pre_active)
        if rec.error_details is None and (rec.exit_code is not None or rec.reason):
            rec.error_details = f"Bot exited with code {rec.exit_code}; reason: {rec.reason}"
        rec.join_evidence = capture_join_evidence(rec, event, frm)
        if unasked_stop(event.get("completion_reason"), stop_requested=rec.stop_requested,
                        pre_active=pre_active, reason_text=event.get("reason")):
            rec.join_evidence = unasked_stop_evidence(rec.join_evidence)
        elif event.get("reason") == CHAT_NOT_READABLE and not rec.stop_requested and rec.join_evidence:
            # The bot calls every stop the user's; this one was its own.
            rec.join_evidence = {**rec.join_evidence, "reason": "unknown", "attribution": "unknown", "source": "derived"}

    @staticmethod
    def _terminal_reason(
        rec: MeetingRecord, event: Dict[str, Any], *, pre_active: bool = False
    ) -> Optional[CompletionReason]:
        """The bot's reason, unless the person stopped the run (`dominant_completion_reason`) or it is
        a stop nobody asked for (`unasked_stop`)."""
        raw = event.get("completion_reason")
        if unasked_stop(raw, stop_requested=rec.stop_requested, pre_active=pre_active,
                        reason_text=event.get("reason")):
            raw = CompletionReason.JOIN_FAILURE.value
        raw = dominant_completion_reason(raw, stop_requested=rec.stop_requested)
        return CompletionReason(raw) if raw else None

    def _keep_forensics(self, rec: MeetingRecord, event: Dict[str, Any]) -> None:
        """On a terminal: trimmed bot logs, resources, transcription and recording faults, transcript gaps, how loud
        the call was, who was there."""
        if event.get("bot_logs"):
            rec.bot_logs, rec.bot_logs_truncated = trim_bot_logs(list(event["bot_logs"]))
        if event.get("bot_resources"):
            rec.bot_resources = dict(event["bot_resources"])
        if event.get("stt_fault"):
            rec.stt_fault = dict(event["stt_fault"])
        rec.recording_fault = sanitize_recording_fault(event.get("recording_fault")) or rec.recording_fault
        gaps = sanitize_transcript_gaps(event.get("transcript_gaps"))
        if gaps:
            rec.transcript_gaps = gaps
            count_transcript_gaps(rec.connection_id, gaps)
        levels = sanitize_audio_levels(event.get("audio_levels"))
        if levels is not None:
            rec.audio_levels = levels
        context = sanitize_retained_context(event.get("retained_context"))
        if context is not None:
            rec.retained_context = context

    def _trail_entry(
        self,
        rec: MeetingRecord,
        event: Dict[str, Any],
        frm: Optional[BotStatus],
        to: BotStatus,
        source: TransitionSource,
    ) -> Dict[str, Any]:
        """One `status_transition` entry. The bot's own timestamp is kept when it sent one
        (`timestamp_source: producer`); for an end the runtime confirmed, the time the runtime saw the workload
        stop (`runtime`); else the time of receipt (`receiver`)."""
        producer_timestamp = event.get("timestamp")
        runtime_timestamp = (
            zoned_time(event.get(RUNTIME_TIMESTAMP))
            if source is TransitionSource.RUNTIME_DESTROY and to in TERMINAL else None
        )
        if producer_timestamp:
            timestamp, timestamp_source = producer_timestamp, "producer"
        elif runtime_timestamp:
            timestamp, timestamp_source = runtime_timestamp, "runtime"
        else:
            timestamp = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            timestamp_source = "receiver"
        entry: Dict[str, Any] = {
            "from": frm.value if frm is not None else None,
            "to": to.value,
            # The bot saw the admission or the leaving. The callback may come late, so its time of
            # receipt cannot be a billing clock.
            "timestamp": timestamp,
            "timestamp_source": timestamp_source,
            "source": source.value,
        }
        if rec.reason is not None and to in TERMINAL:
            entry["reason"] = rec.reason
        elif to is BotStatus.NEEDS_HELP and event.get("reason") is not None:
            # Why the bot asked for a person. A terminal overwrites `rec.reason`: only this entry keeps it.
            entry["reason"] = str(event["reason"])
        if rec.completion_reason is not None:
            entry["completion_reason"] = rec.completion_reason.value
        if rec.failure_stage is not None:
            entry["failure_stage"] = rec.failure_stage.value
        if rec.error_details is not None:
            entry["error_details"] = rec.error_details
        return entry


def capture_join_evidence(
    rec: MeetingRecord, event: Dict[str, Any], frm: Optional[BotStatus]
) -> Optional[Dict[str, Any]]:
    """Why a failed run never got in, or None for a run that had been admitted. Never raises.

    Whether the bot reached the waiting room is read from the record's own history, not the
    payload. `needs_help` alone is not proof of a waiting room: what counts is that
    `awaiting_admission` was ever reported.
    """
    try:
        if rec.failure_stage is FailureStage.ACTIVE:
            # Admitted: whatever ended it afterwards is not a failure to join.
            return None
        stage = rec.failure_stage.value if rec.failure_stage is not None else None
        return evidence_from_event(
            event, stage=stage, reason_text=rec.reason,
            reached_lobby=reached_lobby(rec) or frm is BotStatus.AWAITING_ADMISSION
        )
    except Exception:  # noqa: BLE001 — evidence is a report about a finished run; never fail on it
        return None


def unasked_stop_evidence(evidence: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The evidence of an `unasked_stop`: what the bot measured is kept, its verdict that the user ended
    the run is not."""
    if evidence is None:
        return None
    return {**evidence, "reason": "unknown", "attribution": "system_fault", "source": "derived",
            "detail": "the bot was told to end before it was admitted and no stop was requested: "
                      "a termination signal from outside Vexa (eviction, preemption, node drain, restart)"}
