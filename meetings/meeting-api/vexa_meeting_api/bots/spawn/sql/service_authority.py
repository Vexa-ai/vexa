"""ServiceAuthority, the Postgres side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import inspect, select
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.spawn.debt import book_debt_entry, settle_debt_entry
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT
from vexa_meeting_api.meeting.tables.models import Meeting


def _write_data(row: Meeting, data: dict) -> None:
    """Store what the authority said. `updated_at` moves only with the status: a sweep reads it as the last sign
    of the bot, and an answer given each minute is none."""
    row.data = data
    flag_modified(row, "data")
    if row.updated_at is not None and not inspect(row).attrs.status.history.has_changes():
        flag_modified(row, "updated_at")     # written as it is, so onupdate does not move it


class SqlServiceAuthority:
    """Implements `ports.service_authority.AuthorityDecisions`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def list_service_authority_sessions(self) -> list[dict]:
        """Active admitted sessions carrying the frozen generic authority identity."""
        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.status.in_(("active", "needs_help")),
                    )
                )
            ).scalars().all()
            return [
                _row_to_dict(row)
                for row in rows
                if isinstance(row.data, dict)
                and isinstance(row.data.get("service_authority"), dict)
                and row.data["service_authority"].get("mode")
                in ("enforce", "observe")
            ]

    async def record_service_authority_decision(
        self,
        *,
        meeting_id: int,
        request: Any,
        decision: Any,
    ) -> bool:
        """Persist one request-bound boundary decision under a row lock."""
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("service_identity")
                != request.service_identity
            ):
                return False
            metadata = dict(metadata)
            boundary = request.boundary_at.isoformat()
            prior_boundary = metadata.get("last_boundary_at")
            if prior_boundary == boundary:
                if metadata.get("last_decision_id") != decision.decision_id:
                    raise ValueError(
                        "service-authority boundary decision conflicts"
                    )
                return False
            if prior_boundary:
                prior = datetime.fromisoformat(
                    prior_boundary.replace("Z", "+00:00")
                )
                if prior >= request.boundary_at:
                    return False
            metadata.update(decision.to_record())
            metadata["last_boundary_at"] = boundary
            metadata["last_decision_id"] = decision.decision_id
            # A real decision for a fail-open minute settles that debt entry.
            settle_debt_entry(metadata, boundary)
            if (
                decision.enforced
                and not decision.allow
                and decision.stop_scope == "billable_service"
            ):
                if row.status in ("active", "needs_help"):
                    metadata["teardown_confirmed"] = False
                    data["stop_requested"] = True
                    data[STOP_REQUESTED_AT] = datetime.now(timezone.utc).isoformat()
                    row.status = "stopping"
                else:
                    # A replayed debt minute of a row that is no longer live:
                    # the deny is recorded, there is nothing left to stop.
                    metadata["teardown_confirmed"] = True
                    metadata["teardown_skipped"] = "meeting_not_live"
            data["service_authority"] = metadata
            _write_data(row, data)
            await db.commit()
            return True

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in any status still carrying unsettled fail-open debt.

        ``data @> {"service_authority": {"debt_open": true}}`` (served by the
        whole-column GIN index), so a meeting stopped by a catch-up deny, or
        ended during an outage, still has its remaining minutes replayed.
        """
        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.data.contains(
                            {"service_authority": {"debt_open": True}}
                        ),
                    )
                )
            ).scalars().all()
            return [_row_to_dict(row) for row in rows]

    async def record_service_authority_debt(
        self,
        *,
        meeting_id: int,
        request: Any,
    ) -> bool:
        """Book one fail-open minute as debt under a row lock.

        The boundary is NOT advanced: the next sweep asks the authority about
        the same minute again (same ``request_id``) and the matching decision
        removes the entry.  Returns whether the entry is new.
        """
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if not isinstance(metadata, dict):
                return False
            metadata = dict(metadata)
            if not book_debt_entry(metadata, request):
                return False
            data["service_authority"] = metadata
            _write_data(row, data)
            await db.commit()
            return True

    async def list_service_authority_teardowns(self) -> list[dict]:
        """Durable stop intents that still lack a confirmed runtime teardown."""
        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.status.in_((
                            "active",
                            "needs_help",
                            "stopping",
                        )),
                    )
                )
            ).scalars().all()
            out = []
            for row in rows:
                data = row.data if isinstance(row.data, dict) else {}
                metadata = data.get("service_authority")
                if (
                    isinstance(metadata, dict)
                    and metadata.get("enforced") is True
                    and metadata.get("allow") is False
                    and metadata.get("stop_scope")
                    == "billable_service"
                    and metadata.get("teardown_confirmed") is not True
                ):
                    out.append({
                        "id": row.id,
                        "bot_container_id": row.bot_container_id,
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
        """Lease one stop intent under a row lock so replicas cannot race it."""
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return None
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("enforced") is not True
                or metadata.get("allow") is not False
                or metadata.get("stop_scope") != "billable_service"
                or metadata.get("teardown_confirmed") is True
            ):
                return None
            metadata = dict(metadata)
            prior_claim = metadata.get("teardown_claim_id")
            prior_at = metadata.get("teardown_claimed_at")
            if prior_claim and prior_at:
                try:
                    prior_time = datetime.fromisoformat(
                        prior_at.replace("Z", "+00:00"),
                    ).astimezone(timezone.utc)
                except (TypeError, ValueError):
                    return None
                if (
                    claimed_at.astimezone(timezone.utc) - prior_time
                ).total_seconds() < lease_seconds:
                    return None
            metadata["teardown_claim_id"] = claim_id
            metadata["teardown_claimed_at"] = claimed_at.isoformat()
            data["service_authority"] = metadata
            _write_data(row, data)
            await db.commit()
            return {
                "id": row.id,
                "bot_container_id": row.bot_container_id,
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
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("decision_id") != decision_id
                or metadata.get("teardown_claim_id") != claim_id
                or metadata.get("teardown_confirmed") is True
            ):
                return False
            metadata = dict(metadata)
            metadata["teardown_confirmed"] = True
            metadata["teardown_claim_id"] = None
            metadata["teardown_claimed_at"] = None
            data["service_authority"] = metadata
            _write_data(row, data)
            await db.commit()
            return True
