"""May a calendar occurrence be sent a bot again, given how its last meeting ended.

One rule for calendar sync, the auto-join sweep and the stores: it reads only the row's
`status` and `data`.
"""
from __future__ import annotations

from enum import Enum
from typing import Any, Optional

from vexa_meeting_api.bots.lifecycle.machine import CompletionReason

USER_STOP_REASON = CompletionReason.STOPPED.value

#: Written by `fail_meeting` for a workload that never started. Not a lifecycle.v1 completion reason.
START_FAILED = "start_failed"

#: Reasons that may not hold the next time. A refused knock is not one: new pods already tried it.
TRANSIENT_REASONS: frozenset[CompletionReason] = frozenset({
    CompletionReason.AWAITING_ADMISSION_TIMEOUT,
    CompletionReason.JOIN_FAILURE,
})

#: The reasons an occurrence that was not served may be sent a bot for again.
RETRYABLE_REASONS: frozenset[str] = frozenset(
    {reason.value for reason in TRANSIENT_REASONS} | {START_FAILED}
)

#: Every reason an ended row can carry. A test holds a verdict for each.
KNOWN_REASONS: frozenset[str] = frozenset(
    {reason.value for reason in CompletionReason} | {START_FAILED}
)

#: A run that failed in this stage was in the meeting.
ACTIVE_STAGE = "active"

TERMINAL_STATUSES = ("completed", "failed")


class Disposition(str, Enum):
    """What a terminal row leaves owed to its occurrence."""

    USER_STOPPED = "user_stopped"   # never again: a stop is final, at whatever stage it came
    SERVED = "served"               # never again: the bot was in the meeting, or a new one would meet the same refusal
    RETRY = "retry"                 # again, once the sweep's backoff has passed

    @property
    def dispatchable(self) -> bool:
        """May the occurrence be given another bot (subject to the sweep's backoff)?"""
        return self is Disposition.RETRY


def disposition(row: Any) -> Optional[Disposition]:
    """How an ended meeting row counts for its occurrence; None when the row has not ended.

    In order: the user stopped it; the bot was in the meeting (completed, or failed while
    active); it failed for a retryable reason or with none recorded; anything else is served.
    """
    if not isinstance(row, dict):
        return None
    status = row.get("status")
    if status not in TERMINAL_STATUSES:
        return None
    data = row.get("data") if isinstance(row.get("data"), dict) else {}
    reason = data.get("completion_reason")
    reason = reason if isinstance(reason, str) and reason else None

    # First: a stop while the bot was still joining ends as a failure, and would read as one to retry.
    if data.get("stop_requested") or reason == USER_STOP_REASON:
        return Disposition.USER_STOPPED

    if status == "completed" or data.get("failure_stage") == ACTIVE_STAGE:
        return Disposition.SERVED

    # Before the meeting. A row with no reason is an old one: nothing says its bot was let in.
    if reason is None or reason in RETRYABLE_REASONS:
        return Disposition.RETRY
    return Disposition.SERVED


def may_dispatch_again(row: Any) -> bool:
    """Is this ended row's occurrence still eligible for another auto-join?"""
    verdict = disposition(row)
    return verdict is None or verdict.dispatchable
