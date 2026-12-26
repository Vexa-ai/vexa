"""Fetches a calendar feed from the address a person gave.

``fetch_ics`` dereferences a USER-SUPPLIED URL server-side, so it MUST ride the same pinned
transport the webhook sender uses (``vexa_shared.outbound_url.build_pinned_transport``): the host is
resolved + validated at connect time and the socket dials the validated IP — a DNS-rebinding
flip can never turn the poller into an internal-network probe. The body streams and is abandoned
once it passes ``CALENDAR_MAX_ICS_BYTES``: a secret iCal address exports the whole calendar, past
events included, so the cap is a deployment setting. All of it, from the connection to the last byte, has
``MAX_FETCH_S``.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

log = logging.getLogger(__name__)

#: The feed size cap when ``CALENDAR_MAX_ICS_BYTES`` is unset or unusable.
DEFAULT_MAX_ICS_BYTES = 10 * 1024 * 1024

#: How long one feed may take as a whole. A feed of the default size cap has to come
#: at 90 KB a second for it; one of 1 MB at 9.
MAX_FETCH_S = 120.0

#: Bytes read before the body is judged a feed or not; well over the 200 characters judged.
_SNIFF_BYTES = 4096

#: The operator's list of internal hosts and networks a calendar feed may be served from (a feed
#: inside a corporate network). Deployment configuration only — no user can set or widen it, and it
#: applies to calendar feeds and nothing else. admin-api reads the same key when a feed is saved.
FEED_ALLOW_ENV = "VEXA_CALENDAR_FEED_ALLOW"


def feed_allowance(raw: Optional[str] = None):
    """The ``OperatorAllowance`` for calendar feeds, parsed from ``VEXA_CALENDAR_FEED_ALLOW``
    (``raw`` is the test seam). Raises ``ValueError`` naming a bad entry; the boot calls this once
    so a typo refuses the boot instead of silently refusing every internal feed."""
    from vexa_shared.outbound_url import parse_allowance

    value = os.getenv(FEED_ALLOW_ENV, "") if raw is None else raw
    return parse_allowance(value, what=FEED_ALLOW_ENV)


def build_ics_client(*, timeout_s: float = 15.0, allow=None):
    """A pinned httpx client for ICS fetches — the ONE place the transport is configured.

    A sweep that reuses a single client across a tick's feeds keeps connection pooling and TLS
    handshakes amortized; ``fetch_ics`` builds a per-call one when no client is passed. ``allow``
    defaults to the operator's calendar-feed allowance; the transport still pins every request
    and re-checks at connect, so an allowed host that re-resolves elsewhere is refused.
    """
    import httpx

    from vexa_shared.outbound_url import build_pinned_transport

    return httpx.AsyncClient(
        timeout=timeout_s,
        transport=build_pinned_transport(allow=feed_allowance() if allow is None else allow),
        follow_redirects=False,
    )


def max_ics_bytes() -> int:
    """The feed size cap in bytes, read per call. An unusable value warns and falls back to the
    default: a typo must not stop the sweep or turn into a cap that refuses every feed."""
    raw = (os.getenv("CALENDAR_MAX_ICS_BYTES") or "").strip()
    if not raw:
        return DEFAULT_MAX_ICS_BYTES
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        log.warning("CALENDAR_MAX_ICS_BYTES=%r is not a positive integer; using %d",
                    raw, DEFAULT_MAX_ICS_BYTES)
        return DEFAULT_MAX_ICS_BYTES
    return value


def _human_bytes(n: int) -> str:
    mb = 1024 * 1024
    return f"{n // mb} MB" if n >= mb and n % mb == 0 else f"{n} bytes"


def _not_a_feed(start: bytes) -> Optional[str]:
    """Why these first bytes are not an ICS feed, or ``None`` when they look like one. Judged before
    the size cap, so a large sign-in page is named as a page and not as a feed that is too large."""
    head = start.decode("utf-8", errors="replace").lstrip("\ufeff \t\r\n")[:200].lower()
    if head.startswith("<") or "<html" in head:
        return ("the URL returns a web page, not a calendar feed — in Google Calendar use "
                "Settings → Integrate calendar → 'Secret address in iCal format' (ends in .ics)")
    if "begin:vcalendar" not in head:
        return "the URL doesn't return an ICS calendar (no BEGIN:VCALENDAR)"
    return None


async def _read_feed(resp, cap: int) -> tuple[Optional[str], Optional[str]]:
    """Read an open streaming response up to ``cap`` bytes → ``(text, None)`` or ``(None, reason)``."""
    if resp.status_code in (301, 302, 303, 307, 308):
        return None, "the URL redirects — paste the final feed URL (Google: the 'Secret address in iCal format')"
    if resp.status_code != 200:
        return None, f"the URL answered HTTP {resp.status_code}"
    body = bytearray()
    judged = False
    async for chunk in resp.aiter_bytes():
        body.extend(chunk)
        if not judged and len(body) >= _SNIFF_BYTES:
            judged = True
            reason = _not_a_feed(bytes(body[:_SNIFF_BYTES]))
            if reason is not None:
                return None, reason
        if len(body) > cap:
            return None, (f"the feed is too large (over {_human_bytes(cap)}) — an operator can raise "
                          "CALENDAR_MAX_ICS_BYTES")
    if not judged:
        reason = _not_a_feed(bytes(body))
        if reason is not None:
            return None, reason
    try:
        return body.decode(resp.charset_encoding or "utf-8", errors="replace"), None
    except LookupError:  # a charset name the feed declares and Python does not know
        return body.decode("utf-8", errors="replace"), None


async def fetch_ics(url: str, *, timeout_s: float = 15.0,
                    client=None) -> tuple[Optional[str], Optional[str]]:
    """GET the ICS feed over the SSRF-pinned transport → ``(feed_text, None)`` on success or
    ``(None, human_reason)`` on any failure. The reason is USER-FACING (it becomes the feed's
    ``last_error`` and is shown in the calendar panel), so it names the actual problem — an HTML
    page instead of a feed, a bad status, the size cap in force — never a stack trace. ``timeout_s`` is
    the client's, ``MAX_FETCH_S`` for the whole fetch.

    ``client`` (optional) is a caller-owned pinned client — pass one to share a connection pool
    across a sweep; the caller owns its lifetime."""
    cap = max_ics_bytes()
    limit = asyncio.timeout(MAX_FETCH_S)
    try:
        async with limit:
            if client is not None:
                async with client.stream("GET", url) as resp:
                    return await _read_feed(resp, cap)
            async with build_ics_client(timeout_s=timeout_s) as owned:
                async with owned.stream("GET", url) as resp:
                    return await _read_feed(resp, cap)
    except Exception:
        if limit.expired():
            return None, f"the feed took too long to arrive (over {MAX_FETCH_S:.0f} seconds)"
        return None, "couldn't reach the URL (unreachable, timed out, or a blocked/internal address)"
