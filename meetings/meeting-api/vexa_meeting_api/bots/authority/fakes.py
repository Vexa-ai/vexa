"""A stand-in for the authority. The meeting rows and the runtime have theirs in ``bots/spawn/fakes.py``."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest


class RecordingAuthority:
    """Answers admissions with ``admit`` and continuations with ``continuation``, raising either when it
    is an exception, and keeps every request it was asked."""

    configured = True
    mode = "enforce"

    def __init__(
        self,
        *,
        admit: ServiceAuthorityDecision | Exception | None = None,
        continuation: ServiceAuthorityDecision | Exception | None = None,
        mode: str = "enforce",
        continue_when_unavailable: bool = False,
    ) -> None:
        self.mode = mode
        self.continue_when_unavailable = continue_when_unavailable
        self.admit = admit or decision(allow=True, action="admit")
        self.continuation = continuation or decision(
            allow=True,
            action="continue",
        )
        self.requests: list[ServiceAuthorityRequest] = []

    async def decide(
        self,
        request: ServiceAuthorityRequest,
    ) -> ServiceAuthorityDecision:
        self.requests.append(request)
        result = self.admit if request.action == "admit" else self.continuation
        if isinstance(result, Exception):
            raise result
        return replace(
            result,
            request_id=request.request_id,
            service_identity=request.service_identity,
            enforced=self.mode == "enforce",
        )


def decision(
    *,
    allow: bool,
    action: str,
    reason: str = "allowed",
    decision_id: str | None = None,
    stop_scope: str | None = None,
) -> ServiceAuthorityDecision:
    return ServiceAuthorityDecision(
        authority_version="service-authority.v1",
        decision_id=decision_id or f"decision-{action}-{reason}",
        request_id="fixture-request",
        service_identity="fixture-service",
        allow=allow,
        reason=reason,
        decided_at=datetime.now(timezone.utc),
        stop_scope=stop_scope,
    )
