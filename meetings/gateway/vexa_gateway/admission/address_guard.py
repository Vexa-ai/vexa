"""The gateway's per-address guard, on fastapi-guard.

One ``SecurityConfig`` from the GUARD_* settings: a rate limit per client IP, address lists, and opt-in
country and cloud blocking. ``apply_guard`` installs it as HTTP middleware; ``guard_ws`` runs the same
checks when ``/ws`` connects, which HTTP middleware does not see. It complements the per-user limiter
(``admission/ratelimit.py``), which counts by API key.

Off on purpose: CORS and security headers (not this layer's), and body scanning, since the gateway
passes arbitrary user text and signatures would refuse legitimate content. A fault in a check lets the
request through (``fail_secure=False``), and a Redis outage leaves the rate limit counting in each
process (``redis_fail_open=True``). State is in the deployment's Redis under ``vexa:guard:``.
"""

from __future__ import annotations

import ipaddress
import os
import time
from collections import Counter
from typing import TYPE_CHECKING, Iterable

from guard import (
    WS_CLOSE_IP_BANNED,
    WS_CLOSE_RATE_LIMIT_EXCEEDED,
    SecurityConfig,
    SecurityMiddleware,
    guard_websocket,
    make_guard_websocket,
)
from starlette.exceptions import WebSocketException

from vexa_gateway.declared_settings import ConfigError
from vexa_gateway.logs.scrub import CREDENTIAL_PARAMS
from vexa_gateway.logs import log_event
from vexa_gateway.admission.ratelimit import env_truthy

if TYPE_CHECKING:
    from fastapi import FastAPI, WebSocket

_GUARD_REDIS_PREFIX_DEFAULT = "vexa:guard:"
_GUARD_RATE_LIMIT_RPM_DEFAULT = 600
_GUARD_RATE_LIMIT_WINDOW_DEFAULT = 60
_GUARD_AUTO_BAN_THRESHOLD_DEFAULT = 10
_GUARD_AUTO_BAN_DURATION_DEFAULT = 3600
_GUARD_REDIS_URL_DEFAULT = "redis://redis:6379/0"

# Paths that skip the guard pipeline entirely. guard matches these with
# ``url_path.startswith(path)`` — PREFIX matching, not exact — so a bare ``"/"``
# here would match EVERY path (everything starts with "/") and silently neuter the
# entire guard layer (no rate limit, no IP ban, nothing). The root landing is
# therefore intentionally NOT excluded: it is a cheap route and an IP spending its
# per-minute budget on it is harmless. Kept in sync with the per-key limiter's
# public-infrastructure surface otherwise (docs / openapi / health are public).
_GUARD_EXCLUDE_PATHS = [
    "/docs",
    "/redoc",
    "/openapi.json",
    "/openapi.yaml",
    "/favicon.ico",
    "/static",
    "/health",
    "/status",  # #1964: the public maintenance read is polled like /health (prefix-safe: no
                # other gateway route starts with /status; /bots/status starts with /bots)
    "/version",  # #1136: a dashboard asks it on page load through one server address
]


# What guard-core masks in its own log lines, on top of its defaults: the gateway's credential query
# names, the secrets its own hops carry, and the subprotocol header a browser's /ws key rides in.
_GUARD_LOG_SENSITIVE_PARAMS = frozenset(CREDENTIAL_PARAMS)
_GUARD_LOG_SENSITIVE_HEADERS = frozenset(
    {"x-internal-secret", "x-vexa-identity", "sec-websocket-protocol"}
)


def _guard_csv(env: str) -> list[str]:
    """Parse a comma-separated env var into a stripped, non-empty list."""
    return [value.strip() for value in os.getenv(env, "").split(",") if value.strip()]


# The names guard-core accepts.
_VALID_CLOUD_PROVIDERS = ("AWS", "Azure", "DigitalOcean", "GCP", "Linode", "Vultr")
_CLOUD_PROVIDER_BY_UPPER = {name.upper(): name for name in _VALID_CLOUD_PROVIDERS}


def _validate_block_cloud_providers(env: str, *, normalize: bool) -> set[str]:
    """``GUARD_BLOCK_CLOUD_PROVIDERS``, checked before guard-core refuses it with a bare validation error.

    ``normalize`` accepts any letter case of a provider's name. A region left out of the block
    (``AWS:!us-east-1``) must be spelled as the provider spells it, since guard-core compares it exactly
    and a miss would silently block it too.
    """
    result: set[str] = set()
    for entry in _guard_csv(env):
        provider, marker, region = entry.partition(":!")
        if normalize:
            canonical = _CLOUD_PROVIDER_BY_UPPER.get(provider.upper())
        else:
            canonical = provider if provider in _VALID_CLOUD_PROVIDERS else None
        if canonical is None:
            raise ConfigError(
                f"{env} entry {entry!r} is not a recognized cloud provider. Accepted values: "
                f"{', '.join(_VALID_CLOUD_PROVIDERS)}"
                f"{' (case-insensitive)' if normalize else ''}. Fix or remove the entry and "
                "restart."
            )
        if marker:
            if not region:
                raise ConfigError(
                    f"{env} entry {entry!r} has an empty region after ':!'. Name a region to "
                    "carve out, e.g. 'AWS:!us-east-1', or drop the ':!' suffix to block the "
                    "whole provider. Fix the entry and restart."
                )
            if region != "GLOBAL" and region != region.lower():
                raise ConfigError(
                    f"{env} entry {entry!r} has region {region!r}, which is not lowercase. "
                    "guard-core matches a carve-out region against real provider region "
                    "strings, which are lowercase by convention (e.g. 'us-east-1', "
                    "'asia-south1'), with the single synthetic exception 'GLOBAL', using an "
                    "exact, case-sensitive comparison. An uppercase region here would silently "
                    "never match, and the carve-out would be a no-op. Use the lowercase region "
                    "spelling or 'GLOBAL'. Fix the entry and restart."
                )
        result.add(f"{canonical}{marker}{region}" if marker else canonical)
    return result


def _resolve_block_cloud_providers(env: str) -> set[str]:
    """The providers to block; ``GUARD_BLOCK_CLOUD_PROVIDERS_STRICT`` forgives letter case."""
    strict = _env_bool("GUARD_BLOCK_CLOUD_PROVIDERS_STRICT", False)
    return _validate_block_cloud_providers(env, normalize=strict)


def _validate_ip_or_cidr_csv(env: str) -> list[str]:
    """A list of addresses and ranges; a bad entry stops the start and is named with its setting."""
    entries = _guard_csv(env)
    for entry in entries:
        try:
            if "/" in entry:
                ipaddress.ip_network(entry, strict=False)
            else:
                ipaddress.ip_address(entry)
        except ValueError:
            raise ConfigError(
                f"{env} entry {entry!r} is not a valid IP address or CIDR range. Fix or remove "
                "the entry and restart."
            ) from None
    return entries


def _env_bool(env: str, default: bool) -> bool:
    """Read a boolean env var via the shared truthy set (``1/true/yes/on``, case-insensitive)."""
    raw = os.getenv(env)
    if raw is None:
        return default
    return env_truthy(raw)


def _env_int(env: str, default: int) -> int:
    """Read an int env var, falling back to ``default`` on missing/invalid input."""
    raw = os.getenv(env)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _on_http_block(request: object, payload: dict) -> None:
    """Log an HTTP block in the gateway's own event stream, as ``ws_connect_rejected`` does for ``/ws``.

    ``trigger_info`` is left out: a check may put request header names in it.
    """
    log_event(
        "http_request_blocked",
        audience="system",
        level="warning",
        span="http",
        fields={
            "check_name": payload.get("check_name"),
            "reason": payload.get("reason"),
            "client_ip": payload.get("client_ip"),
            "path": payload.get("path"),
            "method": payload.get("method"),
            "status_code": payload.get("status_code"),
            "passive_mode": payload.get("passive_mode"),
        },
    )


def build_guard_config() -> SecurityConfig:
    """The guard's configuration from the GUARD_* settings; raises :class:`ConfigError` on a bad list."""
    rate_limit_rpm = _env_int("GUARD_RATE_LIMIT_RPM", _GUARD_RATE_LIMIT_RPM_DEFAULT)
    return SecurityConfig(
        enable_redis=_env_bool("GUARD_ENABLE_REDIS", True),
        redis_url=os.getenv("REDIS_URL", _GUARD_REDIS_URL_DEFAULT),
        redis_prefix=os.getenv("GUARD_REDIS_PREFIX", _GUARD_REDIS_PREFIX_DEFAULT),
        enable_rate_limiting=rate_limit_rpm > 0,
        rate_limit=rate_limit_rpm,
        rate_limit_window=_env_int(
            "GUARD_RATE_LIMIT_WINDOW", _GUARD_RATE_LIMIT_WINDOW_DEFAULT
        ),
        enable_ip_banning=True,
        # Off by default: the ban covers HTTP and /ws, over-limit events are counted for the life of the
        # process, and callers behind one address (a proxy missing from GUARD_TRUSTED_PROXIES) share it.
        enable_rate_limit_auto_ban=_env_bool("GUARD_AUTO_BAN_RATE_LIMIT", False),
        auto_ban_threshold=_env_int(
            "GUARD_AUTO_BAN_THRESHOLD", _GUARD_AUTO_BAN_THRESHOLD_DEFAULT
        ),
        auto_ban_duration=_env_int(
            "GUARD_AUTO_BAN_DURATION", _GUARD_AUTO_BAN_DURATION_DEFAULT
        ),
        whitelist=_validate_ip_or_cidr_csv("GUARD_IP_WHITELIST") or None,
        blacklist=_validate_ip_or_cidr_csv("GUARD_IP_BLACKLIST"),
        blocked_countries=_guard_csv("GUARD_BLOCKED_COUNTRIES"),
        block_cloud_providers=_resolve_block_cloud_providers("GUARD_BLOCK_CLOUD_PROVIDERS"),
        trusted_proxies=_validate_ip_or_cidr_csv("GUARD_TRUSTED_PROXIES"),
        trust_x_forwarded_proto=_env_bool("GUARD_TRUST_X_FORWARDED_PROTO", False),
        enable_penetration_detection=False,
        enable_cors=False,
        security_headers={"enabled": False},
        fail_secure=False,
        # Without it the rate limit is skipped while Redis is down. If Redis is down when the guard first
        # initializes, that process counts on its own until it restarts.
        redis_fail_open=True,
        lazy_init=True,
        exclude_paths=_GUARD_EXCLUDE_PATHS,
        on_block=_on_http_block,
        log_sensitive_params=_GUARD_LOG_SENSITIVE_PARAMS,
        log_sensitive_headers=_GUARD_LOG_SENSITIVE_HEADERS,
    )


def apply_guard(app: FastAPI, config: SecurityConfig | None = None) -> None:
    """Add fastapi-guard's ``SecurityMiddleware`` to the gateway.

    No-op when ``GUARD_ENABLED=false`` (operator kill switch). When ``config`` is
    omitted it is built from env via :func:`build_guard_config`.

    Complementary to the per-user ``rate_limiter``: that limiter is keyed by API
    token, guard's by client IP, with auto-banning of repeat offenders. The two
    gate different abuse shapes — many-tokens-from-one-IP (caught by per-IP +
    auto-ban) vs. one-token-across-many-IPs (caught by per-key) — and coexist; the
    per-key limiter is not replaced.
    """
    if not _env_bool("GUARD_ENABLED", True):
        return
    if config is None:
        config = build_guard_config()
    app.add_middleware(SecurityMiddleware, config=config)


def _ip_matches(client_ip: str, entries: Iterable[str]) -> bool:
    """True iff ``client_ip`` is contained in any CIDR/IP in ``entries``.

    A bare IP is a range of one. A malformed entry or ``client_ip`` matches nothing.
    """
    try:
        addr = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for entry in entries:
        entry = entry.strip()
        if not entry:
            continue
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            continue  # skip malformed entry (permissive — do not raise)
        if addr in net:
            return True
    return False


def resolve_ws_client_ip(ws: WebSocket, config: SecurityConfig) -> str:
    """Resolve the client IP from a WebSocket mirroring guard's HTTP path
    (``guard_core.utils.extract_client_ip``).

    When the TCP peer is NOT a trusted proxy, the XFF header is ignored and the
    peer IP is used — so a spoofed XFF from an untrusted source does NOT rotate
    the rate-limit/ban budget (the spoofed-XFF sub-case).

    When the peer IS a trusted proxy, the client IP is taken from the
    ``X-Forwarded-For`` chain at depth ``config.trusted_proxy_depth`` counting
    back from the RIGHTMOST entry (``ips[-trusted_proxy_depth]`` — one hop back
    from the trusted peer when depth=1, the default). This matches guard_core's
    ``_extract_from_forwarded_header`` exactly; the LEFTMOST entry is the most
    attacker-spoofable one and must not be keyed on.
    """
    connecting_ip = ws.client.host if ws.client else "unknown"
    if not config.trusted_proxies:
        return connecting_ip
    if not _ip_matches(connecting_ip, config.trusted_proxies):
        # Untrusted peer: ignore XFF so a spoofed header cannot rotate the budget.
        return connecting_ip
    xff = ws.headers.get("x-forwarded-for")
    if not xff:
        return connecting_ip
    ips = [entry.strip() for entry in xff.split(",")]
    depth = max(1, int(getattr(config, "trusted_proxy_depth", 1) or 1))
    if len(ips) >= depth:
        return ips[-depth] or connecting_ip
    return connecting_ip


# ── /ws (GUARD_WS_ENABLED, default false) ─────────────────────────────────────

#: GUARD_ENABLED=false leaves no middleware to share with: /ws then keeps its own state, in process.
_WS_ALONE: list = []
#: Addresses refused on /ws alone, and their over-limit connects, per process.
_WS_BANNED_UNTIL: dict[str, float] = {}
_WS_OVER_LIMIT: Counter = Counter()


async def guard_ws(ws: WebSocket) -> None:
    """Refuse a ``/ws`` connect from a banned, unlisted or over-limit address: raises
    ``WebSocketException``. The lists, the ban store and the settings are the HTTP guard's; the rate
    limit is ``/ws``'s own budget.

    An address that keeps going over the limit is banned here too. With GUARD_AUTO_BAN_RATE_LIMIT the ban
    is the shared one; without it the ban covers ``/ws`` only, so it cannot refuse the HTTP calls of
    others behind the same address.
    """
    app = ws.scope.get("app")
    config = next((m.kwargs.get("config") for m in getattr(app, "user_middleware", ())
                   if m.cls is SecurityMiddleware), None)
    check = guard_websocket
    if config is None:
        if not _WS_ALONE:
            alone = build_guard_config().model_copy(update={"enable_redis": False})
            _WS_ALONE.append((alone, make_guard_websocket(alone)))
        config, check = _WS_ALONE[0]
    if config.enable_rate_limit_auto_ban or not config.enable_ip_banning:
        await check(ws)
        return

    client_ip = resolve_ws_client_ip(ws, config)
    if _WS_BANNED_UNTIL.get(client_ip, 0.0) > time.monotonic():
        raise WebSocketException(code=WS_CLOSE_IP_BANNED.code, reason=WS_CLOSE_IP_BANNED.reason)
    _WS_BANNED_UNTIL.pop(client_ip, None)
    try:
        await check(ws)
    except WebSocketException as exc:
        if exc.reason == WS_CLOSE_RATE_LIMIT_EXCEEDED.reason:
            _WS_OVER_LIMIT[client_ip] += 1
            if _WS_OVER_LIMIT[client_ip] >= config.auto_ban_threshold:
                del _WS_OVER_LIMIT[client_ip]
                _WS_BANNED_UNTIL[client_ip] = time.monotonic() + config.auto_ban_duration
        raise
