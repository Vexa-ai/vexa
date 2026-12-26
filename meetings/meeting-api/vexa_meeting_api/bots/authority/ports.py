"""What the module needs from outside: the authority itself, the meeting rows that carry a session's
admission, and the runtime that can tear a bot's workload down."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, runtime_checkable

from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest


@runtime_checkable
class ServiceAuthority(Protocol):
    configured: bool
    mode: str           # "enforce", "observe", or "unconfigured"
    #: Whether a bot already in its meeting stays while the authority is unreachable, its minutes
    #: asked about later. False: it is stopped.
    continue_when_unavailable: bool

    async def decide(self, request: ServiceAuthorityRequest) -> ServiceAuthorityDecision:
        """The decision for one request. Raises ServiceAuthorityUnavailable when none can be trusted."""
        ...


class AuthoritySessions(Protocol):
    """The sessions and their decisions, on the meeting rows."""

    async def list_service_authority_sessions(self) -> list[dict]:
        """Every active meeting whose ``data.service_authority`` records an admission."""
        ...

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in any status that still carry a minute the authority never answered."""
        ...

    async def count_active_bots(self, *, user_id: int) -> int:
        ...

    async def record_service_authority_decision(
        self, *, meeting_id: int, request: ServiceAuthorityRequest, decision: ServiceAuthorityDecision
    ) -> bool:
        """Persists one boundary's decision, and with an enforced deny the intent to stop. False when
        this boundary already has one."""
        ...

    async def record_service_authority_debt(self, *, meeting_id: int, request: ServiceAuthorityRequest) -> bool:
        """Books one minute the authority did not answer. False when it is already booked."""
        ...

    async def list_service_authority_teardowns(self) -> list[dict]:
        """Meetings with a stop decided and not yet confirmed."""
        ...

    async def claim_service_authority_teardown(
        self, *, meeting_id: int, claim_id: str, claimed_at: datetime, lease_seconds: int
    ) -> Optional[dict]:
        """Takes one pending stop for ``lease_seconds``; None when another replica holds it."""
        ...

    async def confirm_service_authority_teardown(
        self, *, meeting_id: int, decision_id: str, claim_id: str
    ) -> bool:
        ...


class Workloads(Protocol):
    async def delete_workload(self, workload_id: str) -> None:
        """Tears the bot's workload down. Raises WorkloadUnknown when the runtime does not track it."""
        ...
