"""The sweep that keeps running sessions answerable: every due one-minute boundary is asked in order,
then every stop that a deny decided is carried out."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.authority.minute_boundaries import decide_due_minutes
from vexa_meeting_api.bots.authority.ports import AuthoritySessions, ServiceAuthority, Workloads
from vexa_meeting_api.bots.authority.teardowns import converge_teardowns


@dataclass(frozen=True)
class ServiceAuthoritySweepObservation:
    decisions: int = 0              # boundary decisions newly recorded
    teardowns_confirmed: int = 0
    faults: int = 0                 # sessions or stops this sweep could not move
    debt_settled_count: int = 0     # booked minutes that got their decision in this sweep
    debt_open: bool = False         # whether any session still carries a booked minute


async def run_service_authority_sweep(
    repo: AuthoritySessions,
    runtime: Workloads,
    authority: ServiceAuthority,
    *,
    now: Optional[datetime] = None,
) -> ServiceAuthoritySweepObservation:
    """One sweep. A decision is persisted before the teardown it asks for, so a crash in between leaves
    a pending stop the next sweep resumes, and a confirmed teardown is never invoked again. With no
    authority configured it does nothing."""
    if not authority.configured:
        return ServiceAuthoritySweepObservation()
    observed_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    minutes = await decide_due_minutes(repo, authority, observed_at)
    teardowns, teardown_faults = await converge_teardowns(repo, runtime, observed_at)
    return ServiceAuthoritySweepObservation(
        decisions=minutes.decisions,
        teardowns_confirmed=teardowns,
        faults=minutes.faults + teardown_faults,
        debt_settled_count=minutes.debt_settled,
        debt_open=minutes.debt_open,
    )
