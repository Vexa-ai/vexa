"""Admission decides who is calling and whether they may reach the row their request matched.

``address_guard`` is not re-exported: it needs the guard library, which only the production app loads.
"""
from __future__ import annotations

from vexa_gateway.admission.admission import (Admission, identity_headers, insufficient_scope_response,
                                              is_authority_header)
from vexa_gateway.admission.body_limit import BodyLimitMiddleware
from vexa_gateway.admission.delegation import is_delegated
from vexa_gateway.admission.ratelimit import env_truthy, rate_limiter_from_env
from vexa_gateway.admission.removed_forms import QUERY_KEY_REFUSAL, warn_removed_keys_at_boot
from vexa_gateway.admission.ws_auth import accept, requested_subprotocols, without_vexa, ws_credential

__all__ = [
    "Admission",
    "BodyLimitMiddleware",
    "QUERY_KEY_REFUSAL",
    "accept",
    "env_truthy",
    "identity_headers",
    "insufficient_scope_response",
    "is_authority_header",
    "is_delegated",
    "rate_limiter_from_env",
    "requested_subprotocols",
    "warn_removed_keys_at_boot",
    "without_vexa",
    "ws_credential",
]
