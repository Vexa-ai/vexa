"""Ask the operator's service authority whether this run may start, and keep its answer for the row."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from vexa_meeting_api.bots.authority import (
    ServiceAuthorityDenied,
    ServiceAuthorityRequest,
    ServiceAuthorityUnavailable,
)
from vexa_meeting_api.bots.spawn import admission_queue
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest, may_queue
from vexa_meeting_api.machinery.infra.logs import log_event


@dataclass(frozen=True)
class Admitted:
    record: dict         # data.service_authority: the decision, mode, provider, billing treatment
    account_full: bool   # refused for concurrency alone, and this request may wait in the queue


async def ask_authority(repo: MeetingRepo, authority: Any, ask: SpawnRequest, *, session_uid: str,
                        transcription_provider: Optional[str], reused: Optional[dict],
                        bot_context: Any, cap: Optional[int]) -> Admitted:
    """Decide the run ``meeting-session:<session_uid>``. The identity is the run, not the row: a continued
    meeting is a separate service with a settlement of its own.

    Raises ``ServiceAuthorityUnavailable`` when a configured authority would be asked without a known
    provider, ``ServiceAuthorityDenied`` on a refusal, and ``MaxBotsExceeded`` when a queued start is
    refused for concurrency again (it stays queued).
    """
    own_row = reused or ask.respawn_of
    active = await repo.count_active_bots(
        user_id=ask.user_id, exclude_meeting_id=own_row["id"] if own_row is not None else None)
    if transcription_provider is None and authority.configured:
        raise ServiceAuthorityUnavailable("configured service authority requires resolved service provenance")
    service_identity = f"meeting-session:{session_uid}"
    request = ServiceAuthorityRequest.admit(
        user_id=ask.user_id,
        request_id=f"{service_identity}:admit",
        service_identity=service_identity,
        transcription_provider=transcription_provider or "none",
        active_concurrency=active,
    )
    decision = await authority.decide(request)
    refused = decision.enforced and not decision.allow
    if refused and ask.admit_queued is None:    # its ceiling is its own: `bot_admission_decision` does not name it
        log_event("bot_start_refused_by_authority", audience="system", level="warning", span="bots.create",
                  user_id=ask.user_id, fields={"reason": decision.reason, "decision_id": decision.decision_id,
                                               "running": active, "cap": cap})
    if refused and not _waits_for_a_seat(decision, ask, reused, bot_context, cap):
        raise ServiceAuthorityDenied(
            decision.reason, decision.decision_id,
            message=decision.message, action_url=decision.action_url)
    return Admitted(record=_record(authority, request, decision), account_full=refused)


def _waits_for_a_seat(decision: Any, ask: SpawnRequest, reused: Optional[dict], bot_context: Any,
                      cap: Optional[int]) -> bool:
    """Whether the only refusal is that the account already runs as many bots as it may, on a new meeting
    that may queue."""
    if (decision.reason != admission_queue.AUTHORITY_FULL_REASON
            or ask.respawn_of is not None or reused is not None):
        return False
    if ask.admit_queued is not None:
        raise MaxBotsExceeded(ask.user_id, cap)
    return may_queue(ask, bot_context)


def _record(authority: Any, request: ServiceAuthorityRequest, decision: Any) -> dict:
    """``billing_treatment`` is written here only and no later decision rewrites it: the meeting is rated
    by what it was admitted under."""
    record = {
        **decision.to_record(),
        "mode": authority.mode,
        "service_mode": "bot",
        "transcription_provider": request.transcription_provider,
        "lifecycle_contract_version": request.lifecycle_contract_version,
        "last_boundary_at": None,
        "last_decision_id": decision.decision_id,
        "teardown_confirmed": False,
    }
    if decision.billing_treatment is not None:
        record["billing_treatment"] = decision.billing_treatment
    return record
