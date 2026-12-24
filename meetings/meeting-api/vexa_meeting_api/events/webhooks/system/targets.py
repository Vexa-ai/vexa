"""What an operator's target is: its name, where it may point, and the Redis lists that are its alone."""
from __future__ import annotations

import re
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Optional
from urllib.parse import urlsplit

from vexa_meeting_api.events.webhooks.errors import SystemTargetInvalid

DEFAULT_TARGET_NAME = "default"
TARGET_NAME_PATTERN = r"[a-z][a-z0-9-]{0,31}"
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")

SYSTEM_RETRY_QUEUE_KEY = "webhook:system:retry_queue"
SYSTEM_PROCESSING_KEY = "webhook:system:retry_processing"
SYSTEM_DEAD_LETTER_KEY = "webhook:system:dead_letter"


@dataclass(frozen=True)
class SystemTarget:
    """One target as the operator declared it; `checked_target` says whether it may be used."""

    name: str
    url: str
    secret: str
    allow_private_http: bool = False
    timeout_s: Optional[float] = None  # None: the deployment's default


def checked_target(
    *, name: str, url: str, secret: str, allow_private_http: bool = False, timeout_s: Optional[float] = None,
) -> SystemTarget:
    """The target, or `SystemTargetInvalid` saying which rule it breaks.

    The URL is absolute HTTP(S) with no credentials, query or fragment. Plain HTTP needs the
    operator's explicit opt-in and a loopback, private or in-cluster host. The secret is not empty.
    """
    if not is_target_name(name):
        raise SystemTargetInvalid(f"system webhook target name must match {TARGET_NAME_PATTERN}")
    parsed = urlsplit(url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SystemTargetInvalid("system webhook URL must be absolute HTTP(S)")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SystemTargetInvalid(
            "system webhook URL cannot contain credentials, query or fragment",
        )
    if parsed.scheme == "http":
        if not allow_private_http:
            raise SystemTargetInvalid(
                "system webhook private HTTP requires explicit operator opt-in",
            )
        if not is_private_http_target(parsed.hostname):
            raise SystemTargetInvalid(
                "system webhook HTTP target must be loopback, private IP or "
                "an explicit in-cluster service name",
            )
    if not secret.strip():
        raise SystemTargetInvalid("system webhook secret is required")
    return SystemTarget(name=name, url=url.strip(), secret=secret.strip(),
                        allow_private_http=allow_private_http, timeout_s=timeout_s)


def is_target_name(name: str) -> bool:
    """A lowercase word of at most 32 characters; it is part of the target's Redis keys."""
    return re.fullmatch(TARGET_NAME_PATTERN, name) is not None


def system_queue_keys(name: str = DEFAULT_TARGET_NAME) -> tuple[str, str, str]:
    """`(retry, processing, dead_letter)` for one target.

    The default target keeps the three unnamed keys, so entries queued before an upgrade are
    drained after it; a named target gets `webhook:system:{name}:...`.
    """
    if name == DEFAULT_TARGET_NAME:
        return (
            SYSTEM_RETRY_QUEUE_KEY,
            SYSTEM_PROCESSING_KEY,
            SYSTEM_DEAD_LETTER_KEY,
        )
    return (
        f"webhook:system:{name}:retry_queue",
        f"webhook:system:{name}:retry_processing",
        f"webhook:system:{name}:dead_letter",
    )


def is_private_http_target(hostname: str) -> bool:
    """Loopback, a private or link-local address, `localhost`, a single-label name, or `*.svc[.cluster.local]`."""
    host = hostname.lower()
    try:
        address = ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        return address.is_private or address.is_loopback or address.is_link_local

    if host == "localhost" or host.endswith(".localhost"):
        return True

    labels = host.split(".")
    if not all(_DNS_LABEL.fullmatch(label) for label in labels):
        return False
    if len(labels) == 1:
        return True
    return host.endswith(".svc") or host.endswith(".svc.cluster.local")
