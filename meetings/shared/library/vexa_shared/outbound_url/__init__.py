"""The outbound URL guard (outbound-url.v1): may a service fetch an address a person gave it."""
from vexa_shared.outbound_url.addresses import (is_blocked_hostname, is_blocked_ip, literal_address,
                                                resolve_host)
from vexa_shared.outbound_url.allowance import OperatorAllowance, parse_allowance
from vexa_shared.outbound_url.check import (HostUnresolvedError, PinnedURL, SSRFError, validate_url,
                                            validate_url_async, validate_webhook_url)
from vexa_shared.outbound_url.transport import build_pinned_sync_transport, build_pinned_transport

__all__ = [
    "HostUnresolvedError",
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
    "validate_url_async",
    "validate_webhook_url",
]
