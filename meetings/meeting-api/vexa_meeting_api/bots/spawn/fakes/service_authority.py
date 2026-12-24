"""ServiceAuthority, the stand-in side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from vexa_meeting_api.bots.spawn.debt import book_debt_entry, settle_debt_entry
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT, STOPPED_BY_AUTHORITY


class InMemoryServiceAuthority:
    """Implements `ports.service_authority.AuthorityDecisions`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def list_service_authority_sessions(self) -> list[dict]:
        """Active rows carrying a per-run authority identity."""
        return [
            dict(m)
            for m in self._table.meetings.values()
            if m["status"] in ("active", "needs_help")
            and isinstance(m.get("data", {}).get("service_authority"), dict)
            and m["data"]["service_authority"].get("mode")
            in ("enforce", "observe")
        ]

    async def record_service_authority_decision(
        self,
        *,
        meeting_id: int,
        request: Any,
        decision: Any,
    ) -> bool:
        row = self._table.meetings.get(meeting_id)
        if row is None:
            return False
        metadata = row.get("data", {}).get("service_authority")
        if (
            not isinstance(metadata, dict)
            or metadata.get("service_identity")
            != request.service_identity
        ):
            return False
        boundary = request.boundary_at.isoformat()
        if metadata.get("last_boundary_at") == boundary:
            if metadata.get("last_decision_id") != decision.decision_id:
                raise ValueError(
                    "service-authority boundary decision conflicts"
                )
            return False
        if metadata.get("last_boundary_at"):
            previous = datetime.fromisoformat(
                metadata["last_boundary_at"].replace("Z", "+00:00")
            )
            if previous >= request.boundary_at:
                return False
        metadata.update(decision.to_record())
        metadata["last_boundary_at"] = boundary
        metadata["last_decision_id"] = decision.decision_id
        settle_debt_entry(metadata, boundary)
        if (
            decision.enforced
            and not decision.allow
            and decision.stop_scope == "billable_service"
        ):
            if row["status"] in ("active", "needs_help"):
                metadata["teardown_confirmed"] = False
                row["data"]["stop_requested"] = True
                row["data"][STOP_REQUESTED_AT] = datetime.now(timezone.utc).isoformat()
                row["data"][STOPPED_BY_AUTHORITY] = decision.reason
                row["status"] = "stopping"
            else:
                # Replayed debt minute of a row that is no longer live.
                metadata["teardown_confirmed"] = True
                metadata["teardown_skipped"] = "meeting_not_live"
        return True

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in any status still carrying unsettled fail-open debt."""
        return [
            dict(m)
            for m in self._table.meetings.values()
            if isinstance(m.get("data", {}).get("service_authority"), dict)
            and m["data"]["service_authority"].get("debt_open") is True
        ]

    async def record_service_authority_debt(
        self,
        *,
        meeting_id: int,
        request: Any,
    ) -> bool:
        row = self._table.meetings.get(meeting_id)
        if row is None:
            return False
        metadata = row.get("data", {}).get("service_authority")
        return isinstance(metadata, dict) and book_debt_entry(metadata, request)

    async def list_service_authority_teardowns(self) -> list[dict]:
        out = []
        for row in self._table.meetings.values():
            metadata = row.get("data", {}).get("service_authority")
            if (
                isinstance(metadata, dict)
                and metadata.get("enforced") is True
                and metadata.get("allow") is False
                and metadata.get("stop_scope") == "billable_service"
                and metadata.get("teardown_confirmed") is not True
            ):
                out.append({
                    "id": row["id"],
                    "bot_container_id": row.get("bot_container_id"),
                    "decision_id": metadata.get("decision_id"),
                })
        return out

    async def claim_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        claim_id: str,
        claimed_at: Any,
        lease_seconds: float,
    ) -> Optional[dict]:
        row = self._table.meetings.get(meeting_id)
        metadata = (
            row.get("data", {}).get("service_authority")
            if row is not None
            else None
        )
        if (
            not isinstance(metadata, dict)
            or metadata.get("enforced") is not True
            or metadata.get("allow") is not False
            or metadata.get("stop_scope") != "billable_service"
            or metadata.get("teardown_confirmed") is True
        ):
            return None
        prior_claim = metadata.get("teardown_claim_id")
        prior_at = metadata.get("teardown_claimed_at")
        if prior_claim and prior_at:
            try:
                prior_time = datetime.fromisoformat(
                    prior_at.replace("Z", "+00:00"),
                ).astimezone(timezone.utc)
            except (TypeError, ValueError):
                return None
            if (claimed_at - prior_time).total_seconds() < lease_seconds:
                return None
        metadata["teardown_claim_id"] = claim_id
        metadata["teardown_claimed_at"] = claimed_at.isoformat()
        return {
            "id": row["id"],
            "bot_container_id": row.get("bot_container_id"),
            "decision_id": metadata.get("decision_id"),
            "claim_id": claim_id,
        }

    async def confirm_service_authority_teardown(
        self,
        *,
        meeting_id: int,
        decision_id: str,
        claim_id: str,
    ) -> bool:
        row = self._table.meetings.get(meeting_id)
        metadata = (
            row.get("data", {}).get("service_authority")
            if row is not None
            else None
        )
        if (
            not isinstance(metadata, dict)
            or metadata.get("decision_id") != decision_id
            or metadata.get("teardown_claim_id") != claim_id
            or metadata.get("teardown_confirmed") is True
        ):
            return False
        metadata["teardown_confirmed"] = True
        metadata["teardown_claim_id"] = None
        metadata["teardown_claimed_at"] = None
        return True
