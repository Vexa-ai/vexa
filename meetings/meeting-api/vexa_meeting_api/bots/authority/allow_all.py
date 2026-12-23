"""No authority configured: every session is allowed and nothing is enforced. The self-hosted default."""
from __future__ import annotations

from datetime import datetime, timezone

from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest


class AllowAllServiceAuthority:
    configured = False
    mode = "unconfigured"
    continue_when_unavailable = False

    async def decide(self, request: ServiceAuthorityRequest) -> ServiceAuthorityDecision:
        return ServiceAuthorityDecision.unconfigured(request, datetime.now(timezone.utc))
