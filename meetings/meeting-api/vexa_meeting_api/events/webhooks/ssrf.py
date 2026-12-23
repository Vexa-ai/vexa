"""The outbound URL guard under its old name, for the folders that still import it here.

The guard is `vexa_shared.outbound_url`; a test that stands in for the network replaces the name there.
"""
from vexa_shared.outbound_url import (
    OperatorAllowance,
    PinnedURL,
    SSRFError,
    build_pinned_sync_transport,
    build_pinned_transport,
    is_blocked_hostname,
    is_blocked_ip,
    literal_address,
    parse_allowance,
    resolve_host,
    validate_url,
    validate_webhook_url,
)

__all__ = [
    "OperatorAllowance",
    "PinnedURL",
    "SSRFError",
    "build_pinned_sync_transport",
    "build_pinned_transport",
    "is_blocked_hostname",
    "is_blocked_ip",
    "literal_address",
    "parse_allowance",
    "resolve_host",
    "validate_url",
    "validate_webhook_url",
]
