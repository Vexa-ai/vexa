"""Admission decides who is calling and whether they may reach the row their request matched.

``address_guard`` is not re-exported: it needs the guard library, which only the production app loads.
"""
from __future__ import annotations

from vexa_gateway.admission.admission import (Admission, identity_headers, insufficient_scope_response,
                                              is_authority_header)
from vexa_gateway.admission.body_limit import BodyLimitMiddleware
from vexa_gateway.admission.delegation import is_delegated

__all__ = [
    "Admission",
    "BodyLimitMiddleware",
    "identity_headers",
    "insufficient_scope_response",
    "is_authority_header",
    "is_delegated",
]
