"""Carrying out a stop: every session a deny stopped has its workload torn down, once, by one replica."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from vexa_meeting_api.bots.authority.ports import AuthoritySessions, Workloads

TEARDOWN_LEASE_SECONDS = 60


async def converge_teardowns(
    repo: AuthoritySessions, runtime: Workloads, observed_at: datetime
) -> tuple[int, int]:
    """(teardowns confirmed, faults) over every pending stop."""
    confirmed = faults = 0
    for pending in await repo.list_service_authority_teardowns():
        claim = await _claim(repo, pending, observed_at)
        if claim is None:
            continue
        if not await _tear_down(runtime, claim):
            faults += 1
            continue
        if await repo.confirm_service_authority_teardown(
            meeting_id=claim["id"], decision_id=claim["decision_id"], claim_id=claim["claim_id"]
        ):
            confirmed += 1
    return confirmed, faults


async def _claim(
    repo: AuthoritySessions, pending: dict[str, Any], observed_at: datetime
) -> Optional[dict[str, Any]]:
    """Takes the stop for TEARDOWN_LEASE_SECONDS under a fresh claim id; None when another replica has it."""
    return await repo.claim_service_authority_teardown(
        meeting_id=pending["id"],
        claim_id=f"service-authority-teardown:{uuid4()}",
        claimed_at=observed_at,
        lease_seconds=TEARDOWN_LEASE_SECONDS,
    )


async def _tear_down(runtime: Workloads, claim: dict[str, Any]) -> bool:
    """Whether the workload is positively gone. Any failure leaves the stop pending until the lease
    expires. That includes a runtime that answers WorkloadUnknown: it has forgotten the workload, which
    may still be running, and has not destroyed it."""
    workload_id = claim.get("bot_container_id")
    if not workload_id:
        return False
    try:
        await runtime.delete_workload(workload_id)
    except Exception:
        return False
    return True
