"""One bot session's lifecycle as the machine holds it, and the store that keeps those records.

`MeetingRecord.data` is a write path: every key it projects is merged into the meeting row's
`data` column and is readable from `GET /meetings` the moment it is added here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from vexa_meeting_api.bots.lifecycle.status import (
    FAILURE_STAGE_OF,
    TERMINAL,
    BotStatus,
    CompletionReason,
    FailureStage,
    TransitionSource,
    bot_status_from_persisted,
)
from vexa_meeting_api.machinery.infra.logs import log_event

# A bot's log tail is capped so a runaway buffer cannot bloat the meeting row.
BOT_LOGS_BYTE_BUDGET = 50 * 1024

# Records one process keeps. An end that another replica handled never reaches this one, so the least
# recently used record is dropped past this many; it is made again from the meeting row when its session
# reports next.
MAX_RECORDS = 10_000


@dataclass
class MeetingRecord:
    """The record the machine advances; one per `connection_id` (the session uid).

    `status` is None until the first `joining` lands. Why a run ended (`completion_reason`,
    `failure_stage`) is decided here, on the server, never copied from the bot's payload.
    """

    connection_id: str
    status: Optional[BotStatus] = None
    container_id: Optional[str] = None
    completion_reason: Optional[CompletionReason] = None
    failure_stage: Optional[FailureStage] = None
    reason: Optional[str] = None
    error_details: Optional[str] = None
    exit_code: Optional[int] = None
    history: list[BotStatus] = field(default_factory=list)
    # One entry per move: from, to, timestamp, source, and the terminal attribution.
    status_transition: List[Dict[str, Any]] = field(default_factory=list)
    bot_logs: Optional[List[str]] = None
    bot_logs_truncated: bool = False
    bot_resources: Optional[Dict[str, Any]] = None
    # What degraded the meeting without ending it: the transcription backend refusing audio.
    stt_fault: Optional[Dict[str, Any]] = None
    # Recording was on and nothing was recorded; see recording_fault.py.
    recording_fault: Optional[Dict[str, Any]] = None
    # Audio the bot captured and will never transcribe; see transcript_gaps.py.
    transcript_gaps: Optional[List[Dict[str, Any]]] = None
    # How loud the call was, numbers only; see audio_levels.py.
    audio_levels: Optional[Dict[str, Any]] = None
    # Who was in the meeting and when the platform showed them speaking; see meeting/record/retained_context.py.
    retained_context: Optional[Dict[str, Any]] = None
    # Why a run never reached the meeting; set on a `failed` terminal only.
    join_evidence: Optional[Dict[str, Any]] = None
    # What the bot ran of its hot configuration (a bot-hot.v1 Report).
    bot_hot_ran: Optional[Dict[str, Any]] = None
    # This bot was in the meeting. The trail cannot say it: a continued meeting keeps the
    # trail of the runs before.
    bot_hot_joined: bool = False
    # The person asked the bot to leave; read first when the run's end is attributed.
    stop_requested: bool = False
    last_transition_source: Optional[TransitionSource] = None
    # The record's last move, `(from, to)`, when writing it to the meeting row failed: the sender's repeat
    # of `to` is that move again, not a repeat.
    unstored: Optional[Tuple[Optional[BotStatus], BotStatus]] = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL

    @property
    def data(self) -> Dict[str, Any]:
        """The record as it is merged into the meeting row's `data` column.

        Keys: status_transition, completion_reason, failure_stage, reason, join_evidence,
        bot_hot_ran, last_error, bot_logs, bot_logs_truncated, bot_resources, stop_requested,
        stt_fault, recording_fault, transcript_gaps, audio_levels, retained_context. A key left out here is a fact no
        query can ask about.
        """
        d: Dict[str, Any] = {"status_transition": list(self.status_transition)}
        if self.completion_reason is not None:
            d["completion_reason"] = self.completion_reason.value
        if self.failure_stage is not None:
            d["failure_stage"] = self.failure_stage.value
        if self.reason is not None:
            d["reason"] = self.reason
        if self.join_evidence is not None:
            d["join_evidence"] = dict(self.join_evidence)
        if self.bot_hot_ran is not None:
            d["bot_hot_ran"] = {**self.bot_hot_ran, **({"joined": True} if self.bot_hot_joined else {})}
        if self.error_details is not None:
            d["last_error"] = {
                "exit_code": self.exit_code,
                "reason": self.reason,
                "error_details": self.error_details,
            }
        if self.bot_logs is not None:
            d["bot_logs"] = list(self.bot_logs)
            d["bot_logs_truncated"] = self.bot_logs_truncated
        if self.bot_resources is not None:
            d["bot_resources"] = dict(self.bot_resources)
        if self.stop_requested:
            d["stop_requested"] = True
        if self.stt_fault is not None:
            d["stt_fault"] = dict(self.stt_fault)
        if self.recording_fault is not None:
            d["recording_fault"] = dict(self.recording_fault)
        if self.transcript_gaps:
            d["transcript_gaps"] = [dict(g) for g in self.transcript_gaps]
        if self.audio_levels is not None:
            d["audio_levels"] = {**self.audio_levels, "lanes": [dict(l) for l in self.audio_levels.get("lanes", [])]}
        if self.retained_context is not None:
            d["retained_context"] = dict(self.retained_context)
        return d


class MeetingStore:
    """Records in memory, keyed by `connection_id`, least recently used first. It holds no database handle.

    A record lost on restart, forgotten at its end or dropped past `max_records` is made again from the
    meeting row (`rehydrate`), not from here.
    """

    def __init__(self, max_records: int = MAX_RECORDS) -> None:
        self._records: Dict[str, MeetingRecord] = {}
        self._max_records = max_records

    def get(self, connection_id: str) -> Optional[MeetingRecord]:
        """The record of this session, or None."""
        rec = self._records.pop(connection_id, None)
        if rec is not None:
            self._records[connection_id] = rec
        return rec

    def get_or_create(self, connection_id: str) -> MeetingRecord:
        """The record of this session, made empty when there is none."""
        rec = self.get(connection_id)
        if rec is None:
            rec = MeetingRecord(connection_id=connection_id)
            self._records[connection_id] = rec
            while len(self._records) > self._max_records:
                dropped = self._records.pop(next(iter(self._records)))
                log_event("lifecycle_record_dropped", audience="system", level="warning", span="lifecycle.store",
                          fields={"status": dropped.status.value if dropped.status else None,
                                  "records": self._max_records})
        return rec

    def forget(self, connection_id: str) -> None:
        """Drop the record of a session that ended."""
        self._records.pop(connection_id, None)

    def rehydrate(
        self,
        connection_id: str,
        persisted_status: Optional[str],
        persisted_data: Optional[Dict[str, Any]] = None,
        *,
        replace_stale: bool = False,
    ) -> MeetingRecord:
        """Seed the record from the meeting row's current status, stop flag and trail.

        Seeds only an empty record, so a lagging read cannot undo live local state.
        `replace_stale` overwrites it: used only after a local move was refused, when the row
        may hold progress another replica committed.
        """
        rec = self.get_or_create(connection_id)
        # The stop flag is raised whatever the record holds, and never lowered: the stop path writes it
        # straight to the row, and the terminal reason depends on it.
        if isinstance(persisted_data, dict) and persisted_data.get("stop_requested"):
            rec.stop_requested = True
        # A launch clears `bot_hot_ran`, so what stands there is of this run. Only raised, as above.
        if isinstance(persisted_data, dict) and (persisted_data.get("bot_hot_ran") or {}).get("joined") is True:
            rec.bot_hot_joined = True
        if rec.status is None or replace_stale:
            seeded = bot_status_from_persisted(persisted_status)
            if seeded is not None:
                rec.status = seeded
            if isinstance(persisted_data, dict):
                trail = persisted_data.get("status_transition")
                if isinstance(trail, list):
                    rec.status_transition = [
                        dict(entry) for entry in trail if isinstance(entry, dict)
                    ]
        return rec

    def restart_from_row(
        self, connection_id: str, persisted_status: Optional[str], persisted_data: Optional[Dict[str, Any]]
    ) -> MeetingRecord:
        """Drop the record and seed a new one from the meeting row: the row refused the record's last move."""
        self._records.pop(connection_id, None)
        return self.rehydrate(connection_id, persisted_status, persisted_data)

    def __len__(self) -> int:
        return len(self._records)


def trim_bot_logs(lines: List[str]) -> tuple[List[str], bool]:
    """Keep the newest lines that fit `BOT_LOGS_BYTE_BUDGET`, in order; say whether any were cut."""
    kept: List[str] = []
    used = 0
    for line in reversed(lines):
        size = len(line.encode("utf-8")) + 1  # +1 for the newline
        if used + size > BOT_LOGS_BYTE_BUDGET and kept:
            return list(reversed(kept)), True
        kept.append(line)
        used += size
    return list(reversed(kept)), False


def reached_lobby(rec: MeetingRecord) -> bool:
    """Did this run ever report standing in the waiting room?

    Read from the record's own history and from its trail, which survives a restart; never from the
    bot's payload.
    """
    if BotStatus.AWAITING_ADMISSION in rec.history:
        return True
    for entry in reversed(rec.status_transition):
        to = entry.get("to") if isinstance(entry, dict) else None
        if to == BotStatus.AWAITING_ADMISSION.value:
            return True
        if to == BotStatus.JOINING.value:
            return False  # the start of this run: a continued meeting keeps the trail of the runs before
    return False


def failure_stage_for(rec: MeetingRecord, frm: Optional[BotStatus]) -> FailureStage:
    """The furthest stage a run reached, when it fails from `frm`.

    `needs_help` entered from the waiting room is still a wait for admission. Entered from `joining`
    the bot never got past `joining`, and saying otherwise would read as "the host did not let us in".
    """
    if frm is BotStatus.NEEDS_HELP:
        return FailureStage.AWAITING_ADMISSION if reached_lobby(rec) else FailureStage.JOINING
    return FAILURE_STAGE_OF.get(frm, FailureStage.ACTIVE)
