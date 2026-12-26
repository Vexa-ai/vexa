"""The question put to the authority: may this person's bot session be admitted, or continue through
this one-minute boundary. A probe asks the same with no side effect on the deciding service."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from vexa_meeting_api.bots.authority.contract import (
    ACTIONS,
    TRANSCRIPTION_PROVIDERS,
    Action,
    ServiceMode,
    TranscriptionProvider,
)
from vexa_meeting_api.bots.authority.wire_time import utc, wire_time
from vexa_meeting_api.bots.lifecycle import LIFECYCLE_CONTRACT_VERSION


@dataclass(frozen=True)
class ServiceAuthorityRequest:
    user_id: int
    action: Action
    request_id: str
    service_identity: str
    service_mode: ServiceMode
    transcription_provider: TranscriptionProvider
    lifecycle_contract_version: str
    active_concurrency: int
    admitted_at: Optional[datetime] = None
    boundary_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        """Raises ValueError for a request the contract does not allow: an admission or probe carries no
        timestamps, a continuation carries both, and the boundary never precedes the admission."""
        if (
            isinstance(self.user_id, bool)
            or not isinstance(self.user_id, int)
            or self.user_id <= 0
        ):
            raise ValueError("user_id must be a positive integer")
        if self.action not in ACTIONS:
            raise ValueError("unsupported service-authority action")
        if (
            not isinstance(self.request_id, str)
            or not self.request_id.strip()
            or not isinstance(self.service_identity, str)
            or not self.service_identity.strip()
        ):
            raise ValueError("service-authority request identity is required")
        if self.service_mode != "bot":
            raise ValueError("unsupported service mode")
        if self.transcription_provider not in TRANSCRIPTION_PROVIDERS:
            raise ValueError("unsupported transcription provider")
        if self.lifecycle_contract_version != LIFECYCLE_CONTRACT_VERSION:
            raise ValueError("unsupported lifecycle contract version")
        if (
            isinstance(self.active_concurrency, bool)
            or not isinstance(self.active_concurrency, int)
            or self.active_concurrency < 0
        ):
            raise ValueError("active_concurrency must be a non-negative integer")
        if self.action in ("admit", "probe") and (
            self.admitted_at is not None or self.boundary_at is not None
        ):
            raise ValueError("admission cannot carry active-service timestamps")
        if self.action == "continue" and (
            self.admitted_at is None or self.boundary_at is None
        ):
            raise ValueError("continuation requires admitted_at and boundary_at")
        if self.admitted_at is not None:
            utc(self.admitted_at)
        if self.boundary_at is not None:
            utc(self.boundary_at)
        if (
            self.admitted_at is not None
            and self.boundary_at is not None
            and self.boundary_at < self.admitted_at
        ):
            raise ValueError("service boundary precedes admission")

    @classmethod
    def admit(
        cls,
        *,
        user_id: int,
        request_id: str,
        service_identity: str,
        transcription_provider: TranscriptionProvider,
        active_concurrency: int,
    ) -> "ServiceAuthorityRequest":
        """May this person start a bot now."""
        return cls(
            user_id=user_id,
            action="admit",
            request_id=request_id,
            service_identity=service_identity,
            service_mode="bot",
            transcription_provider=transcription_provider,
            lifecycle_contract_version=LIFECYCLE_CONTRACT_VERSION,
            active_concurrency=active_concurrency,
        )

    @classmethod
    def probe(
        cls,
        *,
        user_id: int,
        request_id: str,
        service_identity: str,
        transcription_provider: TranscriptionProvider,
        active_concurrency: int,
    ) -> "ServiceAuthorityRequest":
        """«May this person start a bot?» with no side effect on the deciding service: no decision row, no
        billing bootstrap, no product event. The same fields as an admission; the answer admits nothing.
        Asked before a bot-account sign-in or check browser opens."""
        return cls(
            user_id=user_id,
            action="probe",
            request_id=request_id,
            service_identity=service_identity,
            service_mode="bot",
            transcription_provider=transcription_provider,
            lifecycle_contract_version=LIFECYCLE_CONTRACT_VERSION,
            active_concurrency=active_concurrency,
        )

    @classmethod
    def continuation(
        cls,
        *,
        user_id: int,
        request_id: str,
        service_identity: str,
        transcription_provider: TranscriptionProvider,
        active_concurrency: int,
        admitted_at: datetime,
        boundary_at: datetime,
    ) -> "ServiceAuthorityRequest":
        """May the session admitted at ``admitted_at`` run past ``boundary_at``."""
        return cls(
            user_id=user_id,
            action="continue",
            request_id=request_id,
            service_identity=service_identity,
            service_mode="bot",
            transcription_provider=transcription_provider,
            lifecycle_contract_version=LIFECYCLE_CONTRACT_VERSION,
            active_concurrency=active_concurrency,
            admitted_at=admitted_at,
            boundary_at=boundary_at,
        )

    def to_wire(self) -> dict[str, Any]:
        """The request body; the two timestamps only on a continuation."""
        body: dict[str, Any] = {
            "user_id": self.user_id,
            "action": self.action,
            "request_id": self.request_id,
            "service_identity": self.service_identity,
            "service_mode": self.service_mode,
            "transcription_provider": self.transcription_provider,
            "lifecycle_contract_version": self.lifecycle_contract_version,
            "active_concurrency": self.active_concurrency,
        }
        if self.action == "continue":
            body["admitted_at"] = wire_time(self.admitted_at)  # type: ignore[arg-type]
            body["boundary_at"] = wire_time(self.boundary_at)  # type: ignore[arg-type]
        return body

    def to_json_bytes(self) -> bytes:
        """The canonical bytes (sorted keys, no white space): what is sent and what is signed."""
        return json.dumps(
            self.to_wire(),
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
