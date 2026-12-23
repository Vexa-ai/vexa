"""Production I/O for calendar sync — the ICS fetch (SSRF-pinned) + the config discovery hop.

``fetch_ics`` dereferences a USER-SUPPLIED URL server-side, so it MUST ride the same pinned
transport the webhook sender uses (``webhooks/ssrf.build_pinned_transport``): the host is
resolved + validated at connect time and the socket dials the validated IP — a DNS-rebinding
flip can never turn the poller into an internal-network probe. The body streams and is abandoned
once it passes ``CALENDAR_MAX_ICS_BYTES``: a secret iCal address exports the whole calendar, past
events included, so the cap is a deployment setting.

``fetch_configs`` asks admin-api's internal edge (X-Internal-Secret) which users have a feed
connected, page by page — the secret URL crosses only this internal hop. An answer it cannot rely on
raises ``CalendarConfigsUnavailable``, so a failed lookup never reads as "no feed connected".
"""
from __future__ import annotations

import logging
import os
from typing import Optional

log = logging.getLogger(__name__)

#: The feed size cap when ``CALENDAR_MAX_ICS_BYTES`` is unset or unusable.
DEFAULT_MAX_ICS_BYTES = 10 * 1024 * 1024

#: Bytes read before the body is judged a feed or not; well over the 200 characters judged.
_SNIFF_BYTES = 4096

#: Users asked for per page of calendar configs.
CONFIGS_PAGE_USERS = 200

#: The operator's list of internal hosts and networks a calendar feed may be served from (a feed
#: inside a corporate network). Deployment configuration only — no user can set or widen it, and it
#: applies to calendar feeds and nothing else. admin-api reads the same key when a feed is saved.
FEED_ALLOW_ENV = "VEXA_CALENDAR_FEED_ALLOW"


def feed_allowance(raw: Optional[str] = None):
    """The ``OperatorAllowance`` for calendar feeds, parsed from ``VEXA_CALENDAR_FEED_ALLOW``
    (``raw`` is the test seam). Raises ``ValueError`` naming a bad entry; the boot calls this once
    so a typo refuses the boot instead of silently refusing every internal feed."""
    from vexa_meeting_api.events.webhooks.ssrf import parse_allowance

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

    from vexa_meeting_api.events.webhooks.ssrf import build_pinned_transport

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
    page instead of a feed, a bad status, the size cap in force — never a stack trace.

    ``client`` (optional) is a caller-owned pinned client — pass one to share a connection pool
    across a sweep; the caller owns its lifetime."""
    cap = max_ics_bytes()
    try:
        if client is not None:
            async with client.stream("GET", url) as resp:
                return await _read_feed(resp, cap)
        async with build_ics_client(timeout_s=timeout_s) as owned:
            async with owned.stream("GET", url) as resp:
                return await _read_feed(resp, cap)
    except Exception:
        return None, "couldn't reach the URL (unreachable, timed out, or a blocked/internal address)"


class CalendarConfigsUnavailable(RuntimeError):
    """admin-api did not answer which calendars are connected. ``reason`` is one fixed word, safe to
    log: no address, credential, response body or underlying exception text."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(f"calendar configs unavailable ({reason})")


async def fetch_configs(admin_api_url: str, internal_secret: str,
                        *, timeout_s: float = 10.0) -> list[dict]:
    """``[{user_id, ics_url, auto_join}]`` from admin-api's internal calendar-configs edge, every
    page of it. ``[]`` means no user has a feed; anything short of the whole answer raises
    ``CalendarConfigsUnavailable``. An admin-api that does not page answers everything at once, with
    no ``next_cursor``."""
    import httpx

    if not (admin_api_url and internal_secret):
        raise CalendarConfigsUnavailable("not_configured")
    url = f"{admin_api_url.rstrip('/')}/internal/calendar-configs"
    params: dict = {"limit": CONFIGS_PAGE_USERS}
    configs: list[dict] = []
    seen: set[str] = set()
    try:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            while True:
                resp = await client.get(url, headers={"X-Internal-Secret": internal_secret},
                                        params=params)
                if resp.status_code in (401, 403):
                    raise CalendarConfigsUnavailable("refused")
                if resp.status_code != 200:
                    raise CalendarConfigsUnavailable("upstream_status")
                body = resp.json()
                page = body.get("configs") if isinstance(body, dict) else None
                if not isinstance(page, list):
                    raise CalendarConfigsUnavailable("response_shape")
                configs.extend(page)
                cursor = body.get("next_cursor")
                if cursor is None:
                    return configs
                if not isinstance(cursor, str) or not cursor or cursor in seen:
                    raise CalendarConfigsUnavailable("response_shape")
                seen.add(cursor)
                params = {"limit": CONFIGS_PAGE_USERS, "cursor": cursor}
    except CalendarConfigsUnavailable:
        raise
    except ValueError:  # the body is not JSON
        raise CalendarConfigsUnavailable("response_shape") from None
    except Exception:
        raise CalendarConfigsUnavailable("unreachable") from None
