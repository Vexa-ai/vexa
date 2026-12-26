"""Service authority: ask a separately deployed authority whether one bot session may be admitted, and
again at each one-minute boundary whether it may continue (service-authority.v1). The folder's one door."""
from vexa_meeting_api.bots.authority.allow_all import AllowAllServiceAuthority
from vexa_meeting_api.bots.authority.config import ServiceAuthorityConfig
from vexa_meeting_api.bots.authority.decision import ServiceAuthorityDecision
from vexa_meeting_api.bots.authority.errors import (
    ServiceAuthorityDenied,
    ServiceAuthorityNoVerdict,
    ServiceAuthorityUnavailable,
    ServiceAuthorityUnreachable,
)
from vexa_meeting_api.bots.authority.from_env import build_service_authority_from_env
from vexa_meeting_api.bots.authority.http_authority import HttpServiceAuthority
from vexa_meeting_api.bots.authority.ports import ServiceAuthority
from vexa_meeting_api.bots.authority.request import ServiceAuthorityRequest
from vexa_meeting_api.bots.authority.sweep import run_service_authority_sweep

__all__ = [
    "AllowAllServiceAuthority",
    "HttpServiceAuthority",
    "ServiceAuthority",
    "ServiceAuthorityConfig",
    "ServiceAuthorityDecision",
    "ServiceAuthorityDenied",
    "ServiceAuthorityNoVerdict",
    "ServiceAuthorityRequest",
    "ServiceAuthorityUnavailable",
    "ServiceAuthorityUnreachable",
    "build_service_authority_from_env",
    "run_service_authority_sweep",
]
