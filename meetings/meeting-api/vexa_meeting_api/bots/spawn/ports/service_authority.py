"""An operator's allow or deny, kept on the meeting it was asked for."""
from __future__ import annotations

from typing import Any, Optional, Protocol, runtime_checkable


@runtime_checkable
class AuthorityDecisions(Protocol):
    async def list_service_authority_sessions(self) -> list[dict]:
        """Admitted open rows that carry a frozen service-authority identity."""
        ...

    async def record_service_authority_decision(
        self,
        *,
        meeting_id: int,
        request: Any,
        decision: Any,
    ) -> bool:
        """Append the next decision in order; False when it was already there."""
        ...

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in ANY status whose ``service_authority.debt_open`` is true, so the debt of a
        meeting stopped by a catch-up deny, or ended during an outage, is still replayed."""
        ...

    async def record_service_authority_debt(
        self,
        *,
        meeting_id: int,
        request: Any,
    ) -> bool:
        """Book one fail-open minute (authority unavailable) as debt WITHOUT advancing
        ``last_boundary_at``; idempotent per boundary. Return whether the entry is new."""
        ...

    async def list_service_authority_teardowns(self) -> list[dict]:
        """Denied meetings whose workload is not yet confirmed gone."""
        ...

    async def claim_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        claim_id: str,
        claimed_at: Any,
        lease_seconds: float,
    ) -> Optional[dict]:
        """Lease one pending teardown, so that one replica does it."""
        ...

    async def confirm_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        decision_id: str,
        claim_id: str,
    ) -> bool:
        """Mark the matching teardown confirmed; a repeat answers False."""
        ...
