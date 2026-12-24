"""Which authority a deployment has, read once from its environment. Unset, every session is allowed."""
from __future__ import annotations

import json
import os
from typing import Mapping, Optional

from vexa_meeting_api.bots.authority.allow_all import AllowAllServiceAuthority
from vexa_meeting_api.bots.authority.config import ServiceAuthorityConfig
from vexa_meeting_api.bots.authority.contract import (
    AUTHORITY_VERSION,
    DEFAULT_CONTINUATION_ON_UNAVAILABLE,
    FAILURE_POLICY,
)
from vexa_meeting_api.bots.authority.errors import ServiceAuthorityConfigInvalid
from vexa_meeting_api.bots.authority.http_authority import HttpServiceAuthority

ENV_CONFIG = "VEXA_SERVICE_AUTHORITY_CONFIG"     # a JSON object with CONFIG_KEYS
ENV_SECRET = "VEXA_SERVICE_AUTHORITY_SECRET"
CONFIG_KEYS = frozenset({
    "url", "contract_version", "timeout_ms", "response_max_age_seconds", "failure_policy",
    "continuation_on_unavailable", "mode",
})
DEFAULT_TIMEOUT_MS = 2_000
DEFAULT_RESPONSE_MAX_AGE_SECONDS = 30
DEFAULT_MODE = "enforce"


def build_service_authority_from_env(
    env: Optional[Mapping[str, str]] = None,
) -> AllowAllServiceAuthority | HttpServiceAuthority:
    """The deployment's authority. ``ENV_CONFIG`` unset: allow all. Set but not a JSON object of
    CONFIG_KEYS, or not a valid config: raises ServiceAuthorityConfigInvalid, so the service does not
    start half-governed."""
    values = os.environ if env is None else env
    raw = (values.get(ENV_CONFIG) or "").strip()
    if not raw:
        return AllowAllServiceAuthority()
    body = _config_object(raw)
    timeout_ms = body.get("timeout_ms", DEFAULT_TIMEOUT_MS)
    if isinstance(timeout_ms, bool) or not isinstance(timeout_ms, (int, float)):
        raise ServiceAuthorityConfigInvalid("service-authority timeout_ms must be numeric")
    return HttpServiceAuthority(ServiceAuthorityConfig(
        url=body.get("url"),
        secret=(values.get(ENV_SECRET) or "").strip(),
        timeout_seconds=timeout_ms / 1_000,
        response_max_age_seconds=body.get("response_max_age_seconds", DEFAULT_RESPONSE_MAX_AGE_SECONDS),
        mode=body.get("mode", DEFAULT_MODE),
        contract_version=body.get("contract_version", AUTHORITY_VERSION),
        failure_policy=body.get("failure_policy", FAILURE_POLICY),
        continuation_on_unavailable=body.get(
            "continuation_on_unavailable", DEFAULT_CONTINUATION_ON_UNAVAILABLE
        ),
    ))


def _config_object(raw: str) -> dict:
    """The setting as a JSON object that names no key outside CONFIG_KEYS."""
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ServiceAuthorityConfigInvalid(f"{ENV_CONFIG} must be valid JSON") from exc
    if not isinstance(body, dict):
        raise ServiceAuthorityConfigInvalid(f"{ENV_CONFIG} must be a JSON object")
    if set(body) - CONFIG_KEYS:
        raise ServiceAuthorityConfigInvalid(f"{ENV_CONFIG} contains unknown fields")
    return body
