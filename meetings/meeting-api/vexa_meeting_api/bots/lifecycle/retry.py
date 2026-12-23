"""Trying a failed join again with a new bot: which reasons are worth it, how often, how far apart.

Nothing in the service calls the controller: a refused Google Meet join is retried by `meet_respawn`, and a
calendar occurrence by the auto-join sweep, whose rule is `occurrence`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from vexa_meeting_api.bots.lifecycle.machine import CompletionReason
from vexa_meeting_api.bots.lifecycle.occurrence import TRANSIENT_REASONS


class RetryClass(str, Enum):
    """How a join-failure reason is treated: retry (transient) or fail (permanent)."""

    TRANSIENT = "transient"
    PERMANENT = "permanent"


def classify_retry(reason: Optional[CompletionReason]) -> RetryClass:
    """The class of a reason. None, or one not known, is permanent."""
    if reason in TRANSIENT_REASONS:
        return RetryClass.TRANSIENT
    return RetryClass.PERMANENT


def is_transient(reason: Optional[CompletionReason]) -> bool:
    return classify_retry(reason) is RetryClass.TRANSIENT


@dataclass
class RetryPolicy:
    """How many tries in all, and the seconds before each."""

    max_attempts: int = 3
    backoff: List[float] = field(default_factory=lambda: [30.0, 120.0, 300.0])

    def delay_for(self, attempt: int) -> float:
        """The wait before try `attempt`, counted from 1; the last wait serves every later one."""
        idx = max(0, min(attempt - 1, len(self.backoff) - 1))
        return self.backoff[idx]


@dataclass
class RetryOutcome:
    """The result of handling one terminal join-failure for a meeting."""

    action: str           # "scheduled_retry" | "exhausted" | "permanent"
    attempt: int          # the attempt number just consumed (0 = the original spawn)
    reason: Optional[str]
    next_at: Optional[float] = None   # when the scheduled retry will fire (clock seconds)
    job_id: Optional[str] = None


#: (meeting id, try) -> the schedule.v1 request that starts a new bot.
RespawnRequestBuilder = Callable[[int, int], Dict[str, Any]]


class JoinRetryController:
    """Schedules a new bot after a join that failed for a transient reason, up to the policy's tries.

    `on_join_failure` answers `scheduled_retry`, `exhausted` or `permanent`; the last two schedule nothing."""

    def __init__(
        self,
        scheduler,
        respawn_request: RespawnRequestBuilder,
        *,
        policy: Optional[RetryPolicy] = None,
    ) -> None:
        self._scheduler = scheduler
        self._respawn_request = respawn_request
        self.policy = policy or RetryPolicy()

    def on_join_failure(
        self, meeting_id: int, reason: Optional[CompletionReason], attempt: int
    ) -> RetryOutcome:
        reason_v = reason.value if reason is not None else None
        if not is_transient(reason):
            return RetryOutcome(action="permanent", attempt=attempt, reason=reason_v)

        next_attempt = attempt + 1
        if next_attempt >= self.policy.max_attempts:
            # The first bot is attempt 0.
            return RetryOutcome(action="exhausted", attempt=attempt, reason=reason_v)

        delay = self.policy.delay_for(next_attempt)
        now = self._scheduler.clock.now()
        execute_at = now + delay
        job = self._scheduler.schedule(
            {
                "execute_at": execute_at,
                "request": self._respawn_request(meeting_id, next_attempt),
                "metadata": {
                    "kind": "join_retry",
                    "meeting_id": meeting_id,
                    "attempt": next_attempt,
                    "reason": reason_v,
                },
                "idempotency_key": f"join_retry:{meeting_id}:{next_attempt}",
            }
        )
        return RetryOutcome(
            action="scheduled_retry",
            attempt=attempt,
            reason=reason_v,
            next_at=execute_at,
            job_id=job["job_id"],
        )
