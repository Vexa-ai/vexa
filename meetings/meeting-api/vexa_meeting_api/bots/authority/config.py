"""The authority a deployment names: its endpoint, shared secret, timeout and mode, each held to what
is safe."""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlparse

from vexa_meeting_api.bots.authority.contract import (
    AUTHORITY_VERSION,
    CONTINUATIONS_ON_UNAVAILABLE,
    DEFAULT_CONTINUATION_ON_UNAVAILABLE,
    FAILURE_POLICY,
    MODES,
)
from vexa_meeting_api.bots.authority.errors import ServiceAuthorityConfigInvalid

MAX_TIMEOUT_SECONDS = 30
MAX_RESPONSE_AGE_SECONDS = 300


@dataclass(frozen=True)
class ServiceAuthorityConfig:
    url: str
    secret: str
    timeout_seconds: float
    response_max_age_seconds: float
    mode: str                                   # one of MODES
    contract_version: str = AUTHORITY_VERSION
    failure_policy: str = FAILURE_POLICY
    #: What happens to a bot already in its meeting when the authority cannot be reached: "stop" it,
    #: or "continue" and ask about those minutes once the authority answers again.
    continuation_on_unavailable: str = DEFAULT_CONTINUATION_ON_UNAVAILABLE

    def __post_init__(self) -> None:
        """Raises ServiceAuthorityConfigInvalid for an unsafe URL, a missing secret, another contract
        version, a failure policy other than closed, an unknown mode, or a time outside its range."""
        safe_url(self.url)
        if not isinstance(self.secret, str) or not self.secret.strip():
            raise ServiceAuthorityConfigInvalid("service-authority secret is required")
        if self.contract_version != AUTHORITY_VERSION:
            raise ServiceAuthorityConfigInvalid("unsupported service-authority contract_version")
        if self.failure_policy != FAILURE_POLICY:
            raise ServiceAuthorityConfigInvalid("service-authority failure_policy must be closed")
        if self.continuation_on_unavailable not in CONTINUATIONS_ON_UNAVAILABLE:
            raise ServiceAuthorityConfigInvalid("service-authority continuation_on_unavailable must be stop or continue")
        if self.mode not in MODES:
            raise ServiceAuthorityConfigInvalid("service-authority mode must be enforce or observe")
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or not (0 < self.timeout_seconds <= MAX_TIMEOUT_SECONDS)
        ):
            raise ServiceAuthorityConfigInvalid("service-authority timeout must be within 0..30 seconds")
        if (
            isinstance(self.response_max_age_seconds, bool)
            or not isinstance(self.response_max_age_seconds, (int, float))
            or not (0 < self.response_max_age_seconds <= MAX_RESPONSE_AGE_SECONDS)
        ):
            raise ServiceAuthorityConfigInvalid("service-authority response age must be within 0..300 seconds")


def safe_url(value: str) -> str:
    """The endpoint URL, when it may carry the secret: https with no credentials, query or fragment;
    plain http only to loopback or an in-cluster name. Raises ServiceAuthorityConfigInvalid."""
    if not isinstance(value, str) or not value:
        raise ServiceAuthorityConfigInvalid("service-authority URL is required")
    try:
        parsed = urlparse(value)
        host = parsed.hostname
    except ValueError as exc:
        raise ServiceAuthorityConfigInvalid("service-authority URL is invalid") from exc
    if (
        not host
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ServiceAuthorityConfigInvalid("service-authority URL must be a credential-free endpoint URL")
    if parsed.scheme == "https":
        return value
    if parsed.scheme != "http":
        raise ServiceAuthorityConfigInvalid("service-authority URL must use https")
    lowered = host.lower()
    loopback = lowered == "localhost"
    try:
        loopback = loopback or ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        pass
    in_cluster = (
        "." not in lowered
        or lowered.endswith(".svc")
        or lowered.endswith(".svc.cluster.local")
    )
    if not (loopback or in_cluster):
        raise ServiceAuthorityConfigInvalid("plain HTTP service-authority URL must be loopback or in-cluster")
    return value
