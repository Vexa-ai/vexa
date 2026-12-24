"""The statuses a bot reports, why a run ended, and the table of legal moves between statuses.

Implements the status vocabulary of lifecycle.v1. Every other file in this module reads
the machine from here; nothing else spells a status or a terminal set.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Optional

from vexa_meeting_api.machinery.infra.env_flags import env_flag


class BotStatus(str, Enum):
    """Where the bot is in its meeting, as the bot reports it (not the state of its workload)."""

    JOINING = "joining"
    AWAITING_ADMISSION = "awaiting_admission"
    ACTIVE = "active"
    NEEDS_HELP = "needs_help"
    COMPLETED = "completed"
    FAILED = "failed"


TERMINAL: frozenset[BotStatus] = frozenset({BotStatus.COMPLETED, BotStatus.FAILED})

# Every status before admission. None: the bot has not reported yet.
PRE_ACTIVE: frozenset[Optional[BotStatus]] = frozenset(
    {None, BotStatus.JOINING, BotStatus.AWAITING_ADMISSION, BotStatus.NEEDS_HELP})

# The machine. A record's first event must be `joining`; a terminal status is never left.
# `joining -> needs_help`: what the bot cannot pass alone (a consent dialog, a captcha) can stand in front
# of the waiting room. `needs_help -> awaiting_admission`: the waiting room showed after the bot had asked.
LEGAL_TRANSITIONS: Dict[Optional[BotStatus], frozenset[BotStatus]] = {
    None: frozenset({BotStatus.JOINING}),
    BotStatus.JOINING: frozenset(
        {BotStatus.AWAITING_ADMISSION, BotStatus.ACTIVE, BotStatus.NEEDS_HELP, BotStatus.FAILED}),
    BotStatus.AWAITING_ADMISSION: frozenset({BotStatus.ACTIVE, BotStatus.NEEDS_HELP, BotStatus.FAILED}),
    BotStatus.NEEDS_HELP: frozenset({BotStatus.AWAITING_ADMISSION, BotStatus.ACTIVE, BotStatus.FAILED}),
    BotStatus.ACTIVE: frozenset({BotStatus.COMPLETED, BotStatus.FAILED}),
    BotStatus.COMPLETED: frozenset(),
    BotStatus.FAILED: frozenset(),
}


def can_transition(frm: Optional[BotStatus], to: BotStatus) -> bool:
    """Is `frm -> to` a legal move of the machine?"""
    return to in LEGAL_TRANSITIONS.get(frm, frozenset())


class IllegalTransition(Exception):
    """An event asked for a move the machine forbids. Carries the edge; the HTTP door answers 409."""

    def __init__(self, connection_id: str, frm: Optional[BotStatus], to: BotStatus):
        self.connection_id = connection_id
        self.frm = frm
        self.to = to
        frm_v = frm.value if frm is not None else "<new>"
        super().__init__(f"Invalid transition: {frm_v} → {to.value} (connection_id={connection_id})")


class CompletionReason(str, Enum):
    """Why a run ended."""

    STOPPED = "stopped"
    LEFT_ALONE = "left_alone"
    STARTUP_ALONE = "startup_alone"
    EVICTED = "evicted"
    AWAITING_ADMISSION_TIMEOUT = "awaiting_admission_timeout"
    AWAITING_ADMISSION_REJECTED = "awaiting_admission_rejected"
    # The platform refused the bot before any host saw a request, on every pod tried.
    # Ours to absorb: never counted as a host's decision.
    PLATFORM_JOIN_REFUSED = "platform_join_refused"
    JOIN_FAILURE = "join_failure"
    AUTH_SESSION_MISSING = "auth_session_missing"
    # The platform says no meeting exists behind the link (a wrong, expired or cancelled one).
    MEETING_NOT_FOUND = "meeting_not_found"
    VALIDATION_ERROR = "validation_error"
    MAX_BOT_TIME_EXCEEDED = "max_bot_time_exceeded"


# The one reason a person's stop resolves to, at every stage.
USER_STOP_REASON = CompletionReason.STOPPED.value


def dominant_completion_reason(reason: Any, *, stop_requested: bool) -> Any:
    """A requested stop wins over whatever reason the run reported.

    A stop that loses a race with a join failure must still read as the person's stop: a row
    whose reason says `join_failure` is eligible to be sent a bot again by every reader that
    never looks at the stop flag. So the rule holds at every write of a terminal reason
    (the sink, the reconcile sweeps, the spawn-failure write), and all of them call this.
    """
    return USER_STOP_REASON if stop_requested else reason


#: Why a bot that has to read the chat first ended by itself (invocation.v1 `chatReadFirst`).
CHAT_NOT_READABLE = "chat_not_readable"


def unasked_stop(reason: Any, *, stop_requested: bool, pre_active: bool, reason_text: Any = None) -> bool:
    """A `stopped` nobody asked for, on a run that was never admitted (`VEXA_RETRY_UNASKED_STOP`).

    A bot ends `stopped` on any termination signal: an eviction, a node drain, a restart. It cannot
    tell those from its user's stop; the row can, because the stop route writes `stop_requested`
    before the bot is told to go. With the setting on, such a run is recorded `join_failure`, which
    is retryable. A bot that would not join without the chat ended by itself: another one would meet the same.
    """
    return (pre_active and reason_text != CHAT_NOT_READABLE and reason == USER_STOP_REASON and not stop_requested
            and env_flag("VEXA_RETRY_UNASKED_STOP", default=False))


class FailureStage(str, Enum):
    """The furthest stage a failed run reached."""

    REQUESTED = "requested"
    JOINING = "joining"
    AWAITING_ADMISSION = "awaiting_admission"
    ACTIVE = "active"


# The stage recorded when a run fails, taken from the status it was in.
# Never read from the bot's payload: the bot stamps a fixed stage on every non-admitted verdict.
# `needs_help` is not here: its stage depends on where it was entered from (`record.failure_stage_for`).
FAILURE_STAGE_OF: Dict[Optional[BotStatus], FailureStage] = {
    None: FailureStage.REQUESTED,
    BotStatus.JOINING: FailureStage.JOINING,
    BotStatus.AWAITING_ADMISSION: FailureStage.AWAITING_ADMISSION,
    BotStatus.ACTIVE: FailureStage.ACTIVE,
}


class TransitionSource(str, Enum):
    """What drove a move; rides the `meeting.status_change` webhook."""

    CREATION = "creation"
    BOT_CALLBACK = "bot_callback"
    USER_STOP = "user_stop"
    SCHEDULER_TIMEOUT = "scheduler_timeout"
    # The runtime confirmed the bot's workload is gone. The only source allowed to force a
    # terminal move from a status the bot itself could not legally end from.
    RUNTIME_DESTROY = "runtime_destroy"


# The meeting row's status -> the machine's status, for restoring a record after a restart.
# The row's vocabulary is wider: `requested` and `stopping` are the service's, not the bot's.
# `stopping` reads as ACTIVE so the bot's `completed` after a stop stays legal; that is sound
# only because a stop writes `stopping` solely over a status in which the bot was in the meeting.
PERSISTED_STATUS_TO_BOT_STATUS: Dict[str, Optional[BotStatus]] = {
    "requested": None,
    "joining": BotStatus.JOINING,
    "awaiting_admission": BotStatus.AWAITING_ADMISSION,
    "needs_help": BotStatus.NEEDS_HELP,
    "active": BotStatus.ACTIVE,
    "stopping": BotStatus.ACTIVE,
    "completed": BotStatus.COMPLETED,
    "failed": BotStatus.FAILED,
}


def bot_status_from_persisted(status: Optional[str]) -> Optional[BotStatus]:
    """The machine's status for a meeting row's status; None for `requested`, unknown or None."""
    if status is None:
        return None
    return PERSISTED_STATUS_TO_BOT_STATUS.get(status)


def _reachable(frm: Optional[BotStatus]) -> frozenset[BotStatus]:
    seen: set[BotStatus] = set()
    ahead = list(LEGAL_TRANSITIONS[frm])
    while ahead:
        status = ahead.pop()
        if status not in seen:
            seen.add(status)
            ahead.extend(LEGAL_TRANSITIONS[status])
    return frozenset(seen)


_AHEAD_OF: Dict[Optional[BotStatus], frozenset[BotStatus]] = {frm: _reachable(frm) for frm in LEGAL_TRANSITIONS}


def moves_row_forward(persisted: Optional[str], to: BotStatus) -> bool:
    """Does writing `to` over a meeting row in status `persisted` take the meeting forward?

    Wider than `can_transition`: a report whose write failed leaves the row more than one move behind, and
    the next report must still land. False when the row is at `to` already, is past it, or has ended. An end
    lands on every row that has none.
    """
    frm = bot_status_from_persisted(persisted)
    return to is not frm and to in _AHEAD_OF[frm]
