"""Adversarial seam test for webhook delivery + exponential-backoff retry.

Pins down the EXACT reliability contract of `vexa_meeting_api.events.webhooks` against a fake
transport we fully control (chosen status / raised timeout / connection error /
recover-after-N) and a real `fakeredis`-backed `RetryQueue`:

  (a) the backoff delays follow the documented exponential schedule + cap;
  (b) 5xx / 429 / timeout / connection-refused retry, but a 4xx (non-429) does NOT — and when it
      answers a retry, the envelope is dead-lettered rather than dropped;
  (c) after the schedule is exhausted the envelope is dropped (not infinite-looped);
  (d) the HMAC signature is computed over `<ts>.<body>` and verifies with the secret;
  (e) only the per-client's configured events are delivered (others suppressed);
  (f) the SSRF guard blocks localhost / 127. / 10. / 172.16. / 192.168. / 169.254. /
      ::1 / internal hostnames, and allows public hosts;
  (g) a successful (2xx) delivery is never re-delivered.

Where the implementation has a real reliability gap, the test is marked
`xfail(strict=True, reason="BUG: ...")` with an expected-vs-actual message, so the gap
is recorded and a future fix flips it green (a regression then re-reds it).

Run: cd meetings/meeting-api && python -m pytest vexa_meeting_api/events/webhooks/tests/test_retry_backoff.py -q
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import pytest

from vexa_meeting_api.events.webhooks.retry_queue import BACKOFF_SCHEDULE, MAX_AGE_SECONDS, RETRY_QUEUE_KEY
from vexa_meeting_api.events.webhooks.sink import DeliveryResult, is_event_enabled
from vexa_meeting_api.events.webhooks import RetryQueue, WebhookSink, drain_retry_queue
from vexa_shared.outbound_url import HostUnresolvedError, SSRFError, validate_webhook_url
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.events.webhooks.signing import build_headers, sign_payload
from vexa_meeting_api.events.webhooks.retry_queue import DEAD_LETTER_KEY, PROCESSING_KEY
from vexa_meeting_api.events.webhooks.retry_worker import DEFAULT_LEASE_SECONDS

SECRET = "whsec_seam_secret"
URL = "https://hooks.example.com/vexa"

# A resolver stub so the SSRF guard never touches DNS for our public test host.
_PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731

# A per-client config: subscribed to meeting.completed, explicitly OFF for status_change.
SUBSCRIBED = {"meeting.completed": True, "meeting.status_change": False}


# ── a scripted transport we fully control ────────────────────────────────────────────


class TimeoutErr(Exception):
    """Stand-in for httpx.TimeoutException."""


class ConnErr(Exception):
    """Stand-in for httpx.ConnectError (connection refused)."""


@dataclass
class ScriptedTransport:
    """A fake transport. Each call pops the next scripted action:

    * an int N      → respond HTTP N
    * an Exception  → raise it (timeout / connection error)
    Falls back to `default_code` once the script is exhausted.
    Records every (url, body, headers) so the test can recompute the HMAC.
    """

    script: List[Any] = field(default_factory=list)
    default_code: int = 200
    received: List[Dict[str, Any]] = field(default_factory=list)
    calls: int = 0

    async def __call__(self, url: str, body: bytes, headers: Dict[str, str]):
        self.calls += 1
        action = self.script.pop(0) if self.script else self.default_code
        self.received.append({"url": url, "body": body, "headers": dict(headers)})
        if isinstance(action, Exception):
            raise action
        return _Resp(action)


@dataclass
class _Resp:
    status_code: int


# A locally-recomputing verifier independent of the implementation's verify_signature,
# so test (d) catches a "signs the wrong bytes" bug rather than agreeing with it.
def _independent_verify(body: bytes, headers: Dict[str, str], secret: str) -> bool:
    import hashlib
    import hmac

    sig = headers.get("X-Webhook-Signature")
    ts = headers.get("X-Webhook-Timestamp")
    if not sig or not ts:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode(), f"{ts}.".encode() + body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(sig, expected)


# ════════════════════════════════════════════════════════════════════════════════════
# (d) HMAC signature is computed over `<ts>.<body>` and verifies with the secret
# ════════════════════════════════════════════════════════════════════════════════════


async def test_delivered_body_hmac_verifies_independently():
    t = ScriptedTransport(default_code=200)
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "delivered" and res.status_code == 200
    rec = t.received[0]
    # Independent recompute (NOT the impl's verify_signature) over ts.body.
    assert _independent_verify(rec["body"], rec["headers"], SECRET), (
        "HMAC must be sha256 over '<X-Webhook-Timestamp>.' + raw body"
    )


def test_signature_signs_ts_dot_body_exactly():
    body = b'{"k":"v"}'
    ts = "1771401720"
    headers = build_headers(SECRET, body, timestamp=ts)
    assert headers["X-Webhook-Signature"] == sign_payload(body, SECRET, ts)
    # Sanity: the signed content is `<ts>.` + body, NOT body alone and NOT `<ts>body`.
    import hashlib
    import hmac

    over_body_only = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    assert headers["X-Webhook-Signature"] != over_body_only, "must include the ts prefix"


def test_no_signature_without_secret():
    headers = build_headers(None, b"{}")
    assert "X-Webhook-Signature" not in headers
    assert "X-Webhook-Timestamp" not in headers
    assert headers["Content-Type"] == "application/json"


# ════════════════════════════════════════════════════════════════════════════════════
# (e) only the per-client's configured events are delivered
# ════════════════════════════════════════════════════════════════════════════════════


async def test_unsubscribed_event_suppressed_no_http():
    t = ScriptedTransport()
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.status_change", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "suppressed"
    assert t.calls == 0, "a suppressed event must not touch the transport"


async def test_subscribed_event_delivered():
    t = ScriptedTransport(default_code=200)
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "delivered"
    assert t.calls == 1


def test_event_filter_defaults_to_completed_only():
    # No config → only the default set (meeting.completed) fires.
    assert is_event_enabled(None, "meeting.completed") is True
    assert is_event_enabled(None, "meeting.status_change") is False
    assert is_event_enabled({}, "meeting.status_change") is False
    # Explicit per-event flag wins over the default.
    assert is_event_enabled({"meeting.status_change": True}, "meeting.status_change") is True
    assert is_event_enabled({"meeting.completed": False}, "meeting.completed") is False


async def test_system_scope_bypasses_filter():
    t = ScriptedTransport(default_code=200)
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.status_change", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, scope="system", events_config=None)
    assert res.status == "delivered"
    assert t.calls == 1


# ════════════════════════════════════════════════════════════════════════════════════
# (f) SSRF guard coverage
# ════════════════════════════════════════════════════════════════════════════════════

# DNS resolver stub that maps any name to loopback (simulates a rebinding attacker).
_LOOPBACK = lambda host: ["127.0.0.1"]  # noqa: E731


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/h",
        "http://localhost:8080/h",
        "https://127.0.0.1/h",
        "http://127.0.0.1:9000/x",
        "http://127.1.2.3/h",            # 127/8 — all loopback
        "http://0.0.0.0/h",              # 0/8
        "http://10.0.0.5/h",             # 10/8 private
        "http://10.255.255.255/h",       # 10/8 boundary
        "http://172.16.0.1/h",           # 172.16/12 private
        "http://172.31.255.254/h",       # 172.16/12 boundary
        "http://192.168.1.10/h",         # 192.168/16 private
        "http://169.254.169.254/latest", # cloud metadata, link-local
        "http://169.254.0.1/h",          # link-local boundary
        "https://[::1]/h",               # ipv6 loopback
        "http://redis/h",                # internal docker service
        "http://meeting-api/internal",   # internal docker service
        "http://metadata.google.internal/",
        "ftp://example.com/h",           # non-http scheme
        "file:///etc/passwd",            # non-http scheme
        "https:///nohost",               # missing hostname
    ],
)
def test_ssrf_blocks(url):
    with pytest.raises(SSRFError):
        validate_webhook_url(url, resolver=_LOOPBACK)


@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.example.com/vexa",
        "http://api.customer.io/webhooks/123",
        "https://93.184.216.34/h",  # literal public IP
        "http://172.32.0.1/h",      # JUST outside 172.16/12 → public
        "http://11.0.0.1/h",        # JUST outside 10/8 → public
    ],
)
def test_ssrf_allows_public(url):
    # WH2: the guard now returns a PinnedURL (a connection-safe handle), not a bare hostname
    # string. Its raw URL value is preserved (Host/SNI), so .url round-trips the original.
    out = validate_webhook_url(url, resolver=_PUBLIC)
    assert out.url == url
    assert out.pinned_ips, "a valid URL must carry the resolved+validated pinned IP(s)"


def test_ssrf_dns_rebinding_to_private_blocked():
    with pytest.raises(SSRFError):
        validate_webhook_url("https://evil.example.com/h", resolver=lambda h: ["10.1.2.3"])


def test_ssrf_unresolvable_blocked():
    with pytest.raises(SSRFError):
        validate_webhook_url("https://nope.invalid/h", resolver=lambda h: [])


async def test_sink_blocked_url_never_touches_transport():
    t = ScriptedTransport()
    sink = WebhookSink(transport=t, resolver=_LOOPBACK)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver("http://localhost/h", env, SECRET, events_config={"meeting.completed": True})
    assert res.status == "blocked"
    assert t.calls == 0


async def test_sink_dials_the_address_it_checked():
    t = ScriptedTransport()
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver("  https://hooks.example.com/vexa\n", env, SECRET,
                             events_config={"meeting.completed": True})
    assert res.status != "blocked", res
    assert [r["url"] for r in t.received] == ["https://hooks.example.com/vexa"]


def test_ssrf_toctou_connect_time_pinning_present():
    # WH2 FIXED: the guard no longer returns a bare re-resolvable hostname URL string. It
    # returns a PinnedURL (a connection-safe handle) carrying the resolved-and-validated IP(s),
    # and the production transport (build_pinned_transport) re-resolves + re-validates + dials
    # the validated IP at connect time — so the submit→connect DNS-rebinding window is closed.
    out = validate_webhook_url("https://hooks.example.com/vexa", resolver=_PUBLIC)
    assert out != "https://hooks.example.com/vexa", (
        "expected guard to return a pinned IP/connection-safe handle, not the original "
        f"hostname URL; got {out!r}"
    )
    # The handle carries the pinned IP the transport must dial (not a re-resolvable hostname).
    assert out.pinned_ips == ["93.184.216.34"], "guard must pin the resolved+validated IP(s)"
    assert out.url == "https://hooks.example.com/vexa", "raw URL preserved for Host/SNI"


async def test_pinned_transport_revalidates_and_pins_at_connect():
    """WH2 (connect half): the pinned transport re-resolves + re-validates the host at the
    moment it dials and PINS to a validated IP — closing the submit→connect rebinding window.

    Drives it with an inner transport that records the actual dialled URL + extensions, so we
    can prove (a) a host that rebinds to loopback BETWEEN submit and connect is rejected at
    connect, and (b) a public host is dialled at its validated IP with Host/SNI preserved.
    """
    import httpx

    from vexa_shared.outbound_url import SSRFError as _SSRF
    from vexa_shared.outbound_url import build_pinned_transport

    dialled: List[httpx.Request] = []

    class _Recorder(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            dialled.append(request)
            return httpx.Response(200, request=request)

    # (a) A host that the connect-time resolver now maps to loopback (a rebind) is REJECTED
    # at connect — the inner transport is never dialled.
    pinned = build_pinned_transport(_Recorder(), resolver=_LOOPBACK)
    async with httpx.AsyncClient(transport=pinned) as client:
        with pytest.raises(_SSRF):
            await client.post("https://rebind.example.com/hook", content=b"{}")
    assert dialled == [], "a connect-time rebind to loopback must never reach the socket"

    # (b) A public host is dialled at its validated IP, with the original Host + TLS SNI kept.
    pinned_ok = build_pinned_transport(_Recorder(), resolver=_PUBLIC)
    async with httpx.AsyncClient(transport=pinned_ok) as client:
        resp = await client.post("https://hooks.example.com/vexa", content=b"{}")
    assert resp.status_code == 200
    assert len(dialled) == 1
    req = dialled[0]
    assert req.url.host == "93.184.216.34", "connection must be pinned to the validated IP"
    assert req.headers.get("Host") == "hooks.example.com", "Host header preserved"
    assert req.extensions.get("sni_hostname") == "hooks.example.com", "TLS SNI preserved"


# ════════════════════════════════════════════════════════════════════════════════════
# (b) which HTTP outcomes retry: 5xx / 429 / timeout / conn-refused YES; 4xx NO
# ════════════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize("code", [500, 502, 503, 429])
async def test_retryable_status_enqueues(code, fake_redis):
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=code)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "queued" and res.queued is True
    assert await queue.depth() == 1, f"HTTP {code} must enqueue for retry"


@pytest.mark.parametrize("exc", [TimeoutErr("timed out"), ConnErr("refused")])
async def test_transport_error_enqueues(exc, fake_redis):
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(script=[exc])
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "queued" and res.queued is True
    assert await queue.depth() == 1, "a timeout / connection error must enqueue for retry"


async def test_a_host_that_does_not_resolve_now_is_tried_again(fake_redis):
    """A failed lookup is a fault of the moment: the event waits like any other transport failure."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport()
    sink = WebhookSink(transport=t, queue=queue, resolver=lambda host: [])
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(f" {URL} ", env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "queued" and res.queued is True
    assert t.calls == 0, "a host with no address is not dialled"

    await drain_retry_queue(fake_redis, t, now=time.time() + BACKOFF_SCHEDULE[0] + 1)
    assert [r["url"] for r in t.received] == [URL]
    assert json.loads(t.received[0]["body"]) == env
    assert await queue.depth() == 0


async def test_an_internal_address_is_refused_and_never_queued(fake_redis):
    queue = RetryQueue(fake_redis)
    sink = WebhookSink(transport=ScriptedTransport(), queue=queue, resolver=lambda host: ["10.0.0.5"])
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "blocked"
    assert await queue.depth() == 0


@pytest.mark.parametrize("code", [400, 401, 403, 404, 410, 422])
async def test_4xx_does_not_retry(code, fake_redis):
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=code)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "failed", f"HTTP {code} is a permanent client error, must NOT retry"
    assert res.status_code == code
    assert await queue.depth() == 0, f"HTTP {code} must not be enqueued"


async def test_3xx_treated_as_failure_not_retried(fake_redis):
    """A 3xx (redirect) is < 300? No — 300 is NOT <300. It's not 5xx/429 either, so it's a
    permanent 'failed' (no retry). Documents the exact boundary at code==300."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=302)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "failed" and res.status_code == 302
    assert await queue.depth() == 0


async def test_299_is_delivered_boundary(fake_redis):
    """code < 300 == delivered; 299 is the last delivered code."""
    t = ScriptedTransport(default_code=299)
    sink = WebhookSink(transport=t, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"meeting": {"id": 1}})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "delivered" and res.status_code == 299


# ════════════════════════════════════════════════════════════════════════════════════
# (a) backoff delays follow the documented exponential schedule + cap
# ════════════════════════════════════════════════════════════════════════════════════


def test_documented_schedule_constants():
    # Pin the exact schedule so a silent edit to the constant trips this test.
    assert BACKOFF_SCHEDULE == [60, 300, 1800, 7200], "1m, 5m, 30m, 2h"
    assert MAX_AGE_SECONDS == 86400  # 24h cap on age
    # No jitter: the schedule is deterministic integers (no randomization).
    assert all(isinstance(d, int) for d in BACKOFF_SCHEDULE)


async def test_enqueue_first_retry_uses_first_backoff(fake_redis):
    queue = RetryQueue(fake_redis)
    await queue.enqueue(url=URL, envelope={"x": 1}, webhook_secret=SECRET, now=1000.0)
    raw = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
    entry = json.loads(raw)
    assert entry["attempt"] == 0
    assert entry["next_retry_at"] == 1000.0 + BACKOFF_SCHEDULE[0], "first retry after 60s"
    assert entry["created_at"] == 1000.0


async def test_backoff_delays_match_schedule_each_sweep(fake_redis):
    """Drive the clock forward sweep-by-sweep and assert the EFFECTIVE wait sequence a target
    experiences is exactly the documented schedule [60, 300, 1800, 7200] (WH3 fixed)."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)  # always fail → keep re-queuing
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)

    base = 10_000_000_000.0
    # Initial sync delivery fails → enqueued with attempt=0, next_retry_at=base+60.
    await sink.deliver(URL, build_envelope("meeting.completed", {"m": 1}), SECRET,
                       events_config=SUBSCRIBED, now=base) if False else None
    # WebhookSink.enqueue() uses time.time() for `now`; enqueue directly for a deterministic clock.
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 1}),
                        webhook_secret=SECRET, now=base)

    # The first wait is the one enqueue set (base+60); each later wait is the one a failed drain
    # sweep sets on the requeued entry. Together they form the effective wait sequence.
    first_due = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))["next_retry_at"]
    effective_delays: List[float] = [first_due - base]
    clock = base
    for _ in range(len(BACKOFF_SCHEDULE) + 2):
        depth = await queue.depth()
        if depth == 0:
            break  # exhausted/dropped
        # Advance just past the due time so the single entry is processed this sweep.
        raw = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        due = json.loads(raw)["next_retry_at"]
        clock = due + 1
        await drain_retry_queue(fake_redis, t, now=clock)
        if await queue.depth() == 0:
            break
        nxt = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
        effective_delays.append(nxt["next_retry_at"] - clock)

    # WH3 FIXED: enqueue sets the first wait to BACKOFF[0] (60) and the drain indexes the NEXT
    # wait by attempt+1, so the effective sequence is exactly [60, 300, 1800, 7200] — the 1m
    # backoff no longer fires twice. The delays SET during drain are BACKOFF_SCHEDULE[1:].
    assert effective_delays == [float(d) for d in BACKOFF_SCHEDULE], (
        f"effective wait sequence diverged from the documented schedule: {effective_delays} "
        f"!= {[float(d) for d in BACKOFF_SCHEDULE]}"
    )


async def test_backoff_caps_at_last_entry(fake_redis):
    """backoff_idx = min(attempt, len-1) — once attempt >= last index the delay is pinned at
    the cap (7200), never growing further. Proven via the requeued delay on the last live sweep."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)
    base = 20_000_000_000.0
    await queue.enqueue(url=URL, envelope={"m": 1}, webhook_secret=SECRET, now=base)

    clock = base
    last_requeue_delay = None
    for _ in range(len(BACKOFF_SCHEDULE) + 2):
        if await queue.depth() == 0:
            break
        raw = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        due = json.loads(raw)["next_retry_at"]
        clock = due + 1
        await drain_retry_queue(fake_redis, t, now=clock)
        if await queue.depth() > 0:
            nxt = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
            last_requeue_delay = nxt["next_retry_at"] - clock
    # The largest delay ever applied is the cap, never exceeded.
    assert last_requeue_delay is None or last_requeue_delay <= float(BACKOFF_SCHEDULE[-1])


# ════════════════════════════════════════════════════════════════════════════════════
# (c) after max attempts the envelope is dropped (no infinite loop)
# ════════════════════════════════════════════════════════════════════════════════════


async def test_exhausted_schedule_drops_entry(fake_redis):
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)  # 500s forever
    base = 30_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 1}),
                        webhook_secret=SECRET, now=base)

    clock = base
    sweeps = 0
    for _ in range(len(BACKOFF_SCHEDULE) + 5):
        if await queue.depth() == 0:
            break
        raw = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        due = json.loads(raw)["next_retry_at"]
        clock = due + 1
        await drain_retry_queue(fake_redis, t, now=clock)
        sweeps += 1
    assert await queue.depth() == 0, "entry must be dropped after the schedule is exhausted"
    # WH3 FIXED: the entry is DELIVERED on attempts 0,1,2,3 (re-queued each time); on the
    # attempt==3 sweep the send runs, fails, and next_idx==4 exhausts the schedule → the
    # entry is dead-lettered instead of re-queued. So it survives exactly len(schedule) due sweeps.
    assert sweeps == len(BACKOFF_SCHEDULE), f"unexpected sweep count {sweeps}"


async def test_total_delivery_attempts_is_bounded(fake_redis):
    """End-to-end: 1 initial sync attempt + 4 drain attempts = exactly 5 HTTP POSTs, then drop.

    WH3 FIXED: the queued entry is delivered on drain attempts 0,1,2,3; the attempt==3 sweep
    fails and exhausts the schedule (dead-lettered, no extra delivery). The bound is the intended
    1 + len(schedule) = 5 and proves there is NO infinite retry loop."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    base = 40_000_000_000.0

    # Initial synchronous attempt (counts as call #1) → enqueues. Uses real time.time() for
    # next_retry_at, so fix up the entry's clock to our deterministic base for the sweeps.
    await sink.deliver(URL, build_envelope("meeting.completed", {"m": 1}), SECRET,
                       events_config=SUBSCRIBED)
    raw = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
    raw["created_at"] = base
    raw["next_retry_at"] = base + BACKOFF_SCHEDULE[0]
    await fake_redis.lset(RETRY_QUEUE_KEY, 0, json.dumps(raw))

    clock = base
    for _ in range(len(BACKOFF_SCHEDULE) + 3):
        if await queue.depth() == 0:
            break
        cur = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        if cur is None:
            break
        clock = json.loads(cur)["next_retry_at"] + 1
        await drain_retry_queue(fake_redis, t, now=clock)

    assert await queue.depth() == 0
    # 1 sync + 4 drain (attempts 0..3; the attempt==3 sweep delivers, fails, then dead-letters) = 5.
    expected_total = 1 + len(BACKOFF_SCHEDULE)
    assert t.calls == expected_total, (
        f"expected 1 sync + {len(BACKOFF_SCHEDULE)} drain attempts = "
        f"{expected_total} total HTTP POSTs (bounded, no infinite loop); got {t.calls}"
    )


async def test_expired_entry_dropped_before_delivery(fake_redis):
    """An entry older than MAX_AGE_SECONDS is dropped on the next sweep without a delivery."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)
    base = 50_000_000_000.0
    await queue.enqueue(url=URL, envelope={"m": 1}, webhook_secret=SECRET, now=base)
    # Sweep far past MAX_AGE → expired branch fires, no delivery, entry gone.
    await drain_retry_queue(fake_redis, t, now=base + MAX_AGE_SECONDS + 1)
    assert await queue.depth() == 0
    assert t.calls == 0, "an expired entry must be dropped without attempting delivery"


async def test_dead_letter_on_permanent_failure(fake_redis, capsys):
    """WH1 FIXED: an envelope that exhausts the schedule lands in the dead-letter queue
    (with routing + last-failure metadata) and emits a `webhook_dead_lettered` log event."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)
    base = 60_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 99}),
                        webhook_secret=SECRET, now=base, label="meeting:99")
    clock = base
    for _ in range(len(BACKOFF_SCHEDULE) + 2):
        if await queue.depth() == 0:
            break
        cur = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        clock = json.loads(cur)["next_retry_at"] + 1
        await drain_retry_queue(fake_redis, t, now=clock)

    # The permanently-failed envelope lands in the dead-letter queue (not silently dropped).
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0, "retry queue must be drained"
    dlq_depth = await fake_redis.llen(DEAD_LETTER_KEY)
    assert dlq_depth == 1, (
        "expected the permanently-failed envelope to land in a dead-letter queue "
        f"('{DEAD_LETTER_KEY}'); found {dlq_depth}"
    )
    record = json.loads(await fake_redis.lindex(DEAD_LETTER_KEY, 0))
    assert record["url"] == URL
    assert record["label"] == "meeting:99"
    assert record["reason"] == "schedule_exhausted"
    assert record["last_status_code"] == 500
    assert record["payload"]["data"] == {"m": 99}  # the original envelope is preserved
    assert record["created_at"] == base

    # An operator-visible log_event was emitted (audience=system, level=warning).
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.strip().startswith("{")]
    dl_logs = [e for e in lines if e.get("event") == "webhook_dead_lettered"]
    assert len(dl_logs) == 1, "expected exactly one webhook_dead_lettered log event"
    log = dl_logs[0]
    assert log["audience"] == "system" and log["level"] == "warning"
    assert log["fields"]["target_host"] == "hooks.example.com"
    assert "url" not in log["fields"]
    assert "/vexa" not in json.dumps(log["fields"])
    assert log["fields"]["reason"] == "schedule_exhausted"
    assert log["fields"]["last_status_code"] == 500


async def test_dead_letter_on_age_expiry(fake_redis, capsys):
    """WH1 FIXED: an age-expired entry is dead-lettered (not silently dropped) without a delivery."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=500)
    base = 61_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 7}),
                        webhook_secret=SECRET, now=base, label="meeting:7")
    await drain_retry_queue(fake_redis, t, now=base + MAX_AGE_SECONDS + 1)
    assert await queue.depth() == 0
    assert t.calls == 0, "an expired entry must be dead-lettered without attempting delivery"
    assert await fake_redis.llen(DEAD_LETTER_KEY) == 1
    record = json.loads(await fake_redis.lindex(DEAD_LETTER_KEY, 0))
    assert record["reason"] == "max_age_exceeded" and record["label"] == "meeting:7"
    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.strip().startswith("{")]
    assert any(
        e.get("event") == "webhook_dead_lettered" and e["fields"]["reason"] == "max_age_exceeded"
        for e in lines
    ), "expected a webhook_dead_lettered log for the age-expired entry"


@pytest.mark.parametrize("code", [301, 400, 401, 403, 404, 410, 422])
async def test_dead_letter_on_permanent_refusal_during_retry(code, fake_redis, capsys):
    """A queued delivery the receiver permanently refuses on a retry (a non-429 4xx / 3xx — e.g. the
    endpoint was removed after a 5xx) is dead-lettered after that ONE attempt: never re-queued, and
    never acked as if it had been delivered."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(script=[code])
    base = 63_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 5}),
                        webhook_secret=SECRET, now=base, label="meeting:5")
    processed = await drain_retry_queue(fake_redis, t, now=base + BACKOFF_SCHEDULE[0] + 1)

    assert processed == 1 and t.calls == 1, "exactly one delivery attempt"
    assert await queue.depth() == 0, f"HTTP {code} on a retry must not be re-queued"
    assert await fake_redis.llen(PROCESSING_KEY) == 0, "the in-flight claim must be released"
    assert await fake_redis.llen(DEAD_LETTER_KEY) == 1, (
        f"HTTP {code} on a retry must land in the dead-letter queue, not vanish"
    )
    record = json.loads(await fake_redis.lindex(DEAD_LETTER_KEY, 0))
    assert record["reason"] == "non_retryable_status"
    assert record["last_status_code"] == code
    assert record["last_error"] == f"HTTP {code}"
    assert record["label"] == "meeting:5"
    assert record["payload"]["data"] == {"m": 5}

    lines = [json.loads(l) for l in capsys.readouterr().out.splitlines() if l.strip().startswith("{")]
    dl_logs = [e for e in lines if e.get("event") == "webhook_dead_lettered"]
    assert len(dl_logs) == 1, "expected exactly one webhook_dead_lettered log event"
    assert dl_logs[0]["fields"]["reason"] == "non_retryable_status"
    assert dl_logs[0]["fields"]["last_status_code"] == code


async def test_retry_delivered_is_acked_not_dead_lettered(fake_redis):
    """Negative control for the permanent-refusal dead-letter: a 2xx on a retry is an ack only."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(script=[204])
    base = 64_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 6}),
                        webhook_secret=SECRET, now=base)
    await drain_retry_queue(fake_redis, t, now=base + BACKOFF_SCHEDULE[0] + 1)

    assert t.calls == 1
    assert await queue.depth() == 0
    assert await fake_redis.llen(PROCESSING_KEY) == 0
    assert await fake_redis.llen(DEAD_LETTER_KEY) == 0, "a delivered entry is never dead-lettered"


async def test_transport_exception_text_is_never_logged_or_dead_lettered(
    fake_redis,
    capsys,
):
    secret_text = "https://hooks.example.com/private/token=do-not-log"
    queue = RetryQueue(fake_redis)
    base = 62_000_000_000.0
    await queue.enqueue(
        url=URL,
        envelope=build_envelope("meeting.completed", {"m": 8}),
        webhook_secret=SECRET,
        now=base,
        label="meeting:8",
    )
    raw = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
    raw["attempt"] = len(BACKOFF_SCHEDULE) - 1
    raw["next_retry_at"] = base
    await fake_redis.lset(RETRY_QUEUE_KEY, 0, json.dumps(raw))

    transport = ScriptedTransport(script=[RuntimeError(secret_text)])
    await drain_retry_queue(fake_redis, transport, now=base + 1)

    record = json.loads(await fake_redis.lindex(DEAD_LETTER_KEY, 0))
    assert record["last_error"] == "transport_exception"
    output = capsys.readouterr().out
    assert secret_text not in output
    assert "/private/" not in output
    assert "token=do-not-log" not in output
    assert "transport_exception" in output


# ════════════════════════════════════════════════════════════════════════════════════
# (g) a successful delivery is never re-delivered
# ════════════════════════════════════════════════════════════════════════════════════


async def test_2xx_never_enqueued(fake_redis):
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(default_code=200)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    env = build_envelope("meeting.completed", {"m": 1})
    res = await sink.deliver(URL, env, SECRET, events_config=SUBSCRIBED)
    assert res.status == "delivered"
    assert await queue.depth() == 0, "a 2xx must never be enqueued for retry"
    # A subsequent drain has nothing to do → no re-delivery.
    processed = await drain_retry_queue(fake_redis, t, now=99_999_999_999.0)
    assert processed == 0
    assert t.calls == 1, "successful delivery must not be re-sent"


async def test_recover_after_n_failures_delivers_once_then_stops(fake_redis):
    """500, 500, then 200: the queue drains to empty after the recovery and is not re-delivered."""
    queue = RetryQueue(fake_redis)
    # Initial sync attempt fails (500); two drain attempts: 500 then 200.
    t = ScriptedTransport(script=[500, 500, 200], default_code=200)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    base = 70_000_000_000.0
    res = await sink.deliver(URL, build_envelope("meeting.completed", {"m": 1}), SECRET,
                             events_config=SUBSCRIBED)
    assert res.status == "queued"

    # Normalize the entry's clock to base for deterministic sweeps.
    raw = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
    raw["created_at"] = base
    raw["next_retry_at"] = base + BACKOFF_SCHEDULE[0]
    await fake_redis.lset(RETRY_QUEUE_KEY, 0, json.dumps(raw))

    clock = base
    for _ in range(len(BACKOFF_SCHEDULE) + 2):
        if await queue.depth() == 0:
            break
        cur = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        clock = json.loads(cur)["next_retry_at"] + 1
        await drain_retry_queue(fake_redis, t, now=clock)

    assert await queue.depth() == 0, "queue must be empty after a successful recovery"
    # 1 sync (500) + drain 500 + drain 200 = 3 HTTP POSTs; the 200 is final, no re-send.
    assert t.calls == 3, f"expected 3 attempts (fail, fail, succeed); got {t.calls}"
    # Extra drain after success is a no-op.
    before = t.calls
    await drain_retry_queue(fake_redis, t, now=clock + 1_000_000)
    assert t.calls == before, "a delivered entry must not be re-delivered"


async def test_at_least_once_redelivered_body_still_verifies(fake_redis):
    """The redelivered body (headers rebuilt with a fresh ts on the drain) still verifies."""
    queue = RetryQueue(fake_redis)
    t = ScriptedTransport(script=[500], default_code=200)
    sink = WebhookSink(transport=t, queue=queue, resolver=_PUBLIC)
    base = 80_000_000_000.0
    await sink.deliver(URL, build_envelope("meeting.completed", {"m": 1}), SECRET,
                       events_config=SUBSCRIBED)
    raw = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))
    raw["next_retry_at"] = base
    await fake_redis.lset(RETRY_QUEUE_KEY, 0, json.dumps(raw))
    await drain_retry_queue(fake_redis, t, now=base + 1)
    assert await queue.depth() == 0
    redelivered = t.received[-1]
    assert _independent_verify(redelivered["body"], redelivered["headers"], SECRET), (
        "redelivered envelope must carry a valid HMAC over its fresh ts"
    )


# ════════════════════════════════════════════════════════════════════════════════════
# (h) crash-safety: the reliable-queue processing list (issue #520 — V2)
#
# The old drain LPOPped every entry into a process-local list and RPUSHed it back only at
# the END of the sweep — a crash mid-sweep lost every popped entry. The fix moves each entry
# atomically into a Redis PROCESSING_KEY list (RPOPLPUSH) while in-flight, so a crash leaves it
# recoverable; the next tick reclaims processing entries older than the lease. These tests pin
# that no entry is EVER held only in process memory, and that redelivery is bounded by the lease
# (so a live delivery is never reclaimed out from under itself).
# ════════════════════════════════════════════════════════════════════════════════════


class CrashTransport:
    """Simulates a worker crash MID-DELIVERY: raises ``asyncio.CancelledError`` (a BaseException),
    which ``post_signed``'s ``except Exception`` does NOT catch, so it propagates out of the sweep
    exactly as a killed task would — after the entry is already in the processing list."""

    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, url: str, body: bytes, headers: Dict[str, str]):
        self.calls += 1
        raise asyncio.CancelledError()


async def test_crash_mid_sweep_entry_survives_in_processing_and_redelivers(fake_redis):
    """V2 red→green: a crash between claim and ack leaves the entry in the PROCESSING list (not
    lost, as the base-sha LPOP-hold-RPUSH drain would); it is reclaimed and redelivered after the
    lease expires. Within the lease it is NOT redelivered (a live delivery isn't reclaimed twice)."""
    queue = RetryQueue(fake_redis)
    base = 90_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 1}),
                        webhook_secret=SECRET, now=base)
    due = base + BACKOFF_SCHEDULE[0]  # base + 60

    # 1. A sweep crashes mid-delivery → CancelledError propagates, entry stranded in processing.
    crash = CrashTransport()
    with pytest.raises(asyncio.CancelledError):
        await drain_retry_queue(fake_redis, crash, now=due + 1)
    assert crash.calls == 1
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0, "the entry was claimed OUT of the queue"
    assert await fake_redis.llen(PROCESSING_KEY) == 1, (
        "the in-flight entry SURVIVES in the processing list (base sha would have lost it)"
    )

    # 2. A sweep WITHIN the lease must not reclaim/redeliver it (still a live claim).
    healthy = ScriptedTransport(default_code=200)
    await drain_retry_queue(fake_redis, healthy, now=due + 1 + DEFAULT_LEASE_SECONDS - 5)
    assert healthy.calls == 0, "a within-lease in-flight entry is not reclaimed"
    assert await fake_redis.llen(PROCESSING_KEY) == 1

    # 3. A sweep AFTER the lease reclaims the orphaned entry and redelivers it.
    await drain_retry_queue(fake_redis, healthy, now=due + 1 + DEFAULT_LEASE_SECONDS + 1)
    assert healthy.calls == 1, "the orphaned entry is reclaimed + redelivered past the lease"
    assert await fake_redis.llen(PROCESSING_KEY) == 0, "delivered → removed from processing"
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0, "delivered → not re-queued"
    # Redelivery is at-least-once; #519's deterministic event_id lets the receiver dedupe it, and
    # the redelivered body still verifies under a fresh timestamp.
    redelivered = healthy.received[-1]
    assert _independent_verify(redelivered["body"], redelivered["headers"], SECRET)
    orig_event_id = json.loads(redelivered["body"])["event_id"]
    assert orig_event_id, "the redelivered envelope carries its (deterministic) event_id for dedupe"


async def test_reclaim_recovers_unstamped_processing_entry(fake_redis):
    """A crash in the tiny gap between the RPOPLPUSH claim and the lease stamp leaves a processing
    entry with NO claim timestamp — it must still be reclaimed (treated as infinitely stale), not
    stranded forever."""
    base = 91_000_000_000.0
    entry = {
        "url": URL, "payload": build_envelope("meeting.completed", {"m": 2}),
        "webhook_secret": SECRET, "label": "", "attempt": 0,
        "next_retry_at": base + BACKOFF_SCHEDULE[0], "created_at": base,
    }
    await fake_redis.rpush(PROCESSING_KEY, json.dumps(entry))  # unstamped, as if crashed pre-stamp

    healthy = ScriptedTransport(default_code=200)
    await drain_retry_queue(fake_redis, healthy, now=base + BACKOFF_SCHEDULE[0] + 1)
    assert healthy.calls == 1, "an unstamped processing entry is reclaimed and delivered"
    assert await fake_redis.llen(PROCESSING_KEY) == 0
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0


async def test_normal_sweep_never_leaks_into_processing(fake_redis):
    """Invariant: after a fully-resolved sweep the processing list is EMPTY — a reschedule returns
    the entry to the queue, a delivery drops it, neither leaves it stranded in processing."""
    queue = RetryQueue(fake_redis)
    base = 92_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 3}),
                        webhook_secret=SECRET, now=base)

    # A failing sweep reschedules → processing empty, entry back in the queue.
    await drain_retry_queue(fake_redis, ScriptedTransport(default_code=500),
                            now=base + BACKOFF_SCHEDULE[0] + 1)
    assert await fake_redis.llen(PROCESSING_KEY) == 0, "a resolved reschedule leaves processing empty"
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 1, "the rescheduled entry is back in the queue"

    # A succeeding sweep drops it → both lists empty.
    nxt = json.loads(await fake_redis.lindex(RETRY_QUEUE_KEY, 0))["next_retry_at"]
    await drain_retry_queue(fake_redis, ScriptedTransport(default_code=200), now=nxt + 1)
    assert await fake_redis.llen(PROCESSING_KEY) == 0
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0, "delivered → drained, nothing stranded"


async def test_dead_letter_leaves_processing_empty(fake_redis):
    """A schedule-exhausted entry is dead-lettered AND removed from the processing list (not left
    stranded there once it has reached the DLQ)."""
    queue = RetryQueue(fake_redis)
    base = 93_000_000_000.0
    await queue.enqueue(url=URL, envelope=build_envelope("meeting.completed", {"m": 4}),
                        webhook_secret=SECRET, now=base, label="meeting:4")
    t = ScriptedTransport(default_code=500)
    for _ in range(len(BACKOFF_SCHEDULE) + 2):
        if await queue.depth() == 0:
            break
        cur = await fake_redis.lindex(RETRY_QUEUE_KEY, 0)
        await drain_retry_queue(fake_redis, t, now=json.loads(cur)["next_retry_at"] + 1)
    assert await fake_redis.llen(RETRY_QUEUE_KEY) == 0
    assert await fake_redis.llen(PROCESSING_KEY) == 0, "dead-lettered entry not stranded in processing"
    assert await fake_redis.llen(DEAD_LETTER_KEY) == 1, "it landed in the dead-letter list"


async def test_a_silent_host_does_not_hold_up_another_hosts_retries(fake_redis):
    """Entries of a host that times out are put back unsent after its first timeout in a pass, as they
    were; another host's entry is sent in the same pass."""
    calls: List[str] = []

    async def transport(url, body, headers):
        calls.append(url)
        if "silent" in url:
            raise TimeoutErr("no answer")
        return _Resp(200)

    queue = RetryQueue(fake_redis)
    base = 65_000_000_000.0
    for i in range(200):
        await queue.enqueue(url="https://silent.example.com/hook", webhook_secret=SECRET, now=base,
                            envelope=build_envelope("meeting.completed", {"m": i}))
    await queue.enqueue(url="https://other.example.com/hook", webhook_secret=SECRET, now=base,
                        envelope=build_envelope("meeting.completed", {"m": "other"}))
    await drain_retry_queue(fake_redis, transport, now=base + BACKOFF_SCHEDULE[0] + 1)

    assert calls.count("https://other.example.com/hook") == 1
    assert calls.count("https://silent.example.com/hook") == 1
    assert await queue.depth() == 200 and await fake_redis.llen(PROCESSING_KEY) == 0
    attempts = sorted(json.loads(raw).get("attempt", 0) for raw in await fake_redis.lrange(RETRY_QUEUE_KEY, 0, -1))
    assert attempts == [0] * 199 + [1], "only the one tried counts an attempt"


async def test_a_receiver_whose_host_does_not_resolve_is_tried_once_in_a_pass(fake_redis):
    calls = []

    async def transport(url, body, headers):
        calls.append(url)
        raise HostUnresolvedError("URL hostname could not be resolved")

    queue = RetryQueue(fake_redis)
    for n in range(3):
        await queue.enqueue(url=URL, webhook_secret=SECRET, now=1000.0,
                            envelope=build_envelope("meeting.completed", {"n": n}))
    await drain_retry_queue(fake_redis, transport, now=1000.0 + BACKOFF_SCHEDULE[0] + 1)
    assert calls == [URL]
    assert await queue.depth() == 3, "the others wait for the next pass"


async def test_a_silent_receiver_does_not_hold_up_another_on_the_same_host(fake_redis):
    """Two customers' receivers share one host; the one that times out does not keep the other waiting."""
    calls: List[str] = []

    async def transport(url, body, headers):
        calls.append(url)
        if url.endswith("/silent"):
            raise TimeoutErr("no answer")
        return _Resp(200)

    queue = RetryQueue(fake_redis)
    base = 65_000_000_000.0
    for path in ("silent", "other", "silent"):  # the silent one is met first, whichever end is drained
        await queue.enqueue(url=f"https://hooks.example.com/{path}", webhook_secret=SECRET, now=base,
                            envelope=build_envelope("meeting.completed", {"m": path}))
    await drain_retry_queue(fake_redis, transport, now=base + BACKOFF_SCHEDULE[0] + 1)

    assert calls.count("https://hooks.example.com/other") == 1
    assert calls.count("https://hooks.example.com/silent") == 1
