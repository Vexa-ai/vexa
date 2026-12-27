"""Several operator-owned terminal targets, each isolated from the others.

The legacy target (VEXA_SYSTEM_WEBHOOK_URL + _SECRET) keeps its keys, queues and wire bytes. Each
further target (VEXA_SYSTEM_WEBHOOK_TARGETS + VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS) receives the same
envelope signed with its OWN secret, and retries / dead-letters from its OWN lists, so one failing
or slow target never delays or drops delivery to another.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks.retry_queue import BACKOFF_SCHEDULE, MAX_AGE_SECONDS
from vexa_meeting_api.events.webhooks.system.targets import (
    SYSTEM_DEAD_LETTER_KEY,
    SYSTEM_PROCESSING_KEY,
    SYSTEM_RETRY_QUEUE_KEY,
    system_queue_keys,
)
from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.events.webhooks import RetryQueue, build_system_webhook_from_env, run_system_drain_loop
from vexa_meeting_api.events.webhooks.system.envelope import minimal_terminal_envelope
from vexa_meeting_api.events.webhooks.signing import sign_payload, verify_signature

from doubles.pytest_fixtures import FakeResponse
from doubles.places import FIXTURES

WEBAPP_URL = "http://webapp:3000/api/hooks/meeting-completed"
WEBAPP_SECRET = "webapp-system-secret"
BRAIN_URL = "https://brain.example/hooks/vexa-meetings"
BRAIN_SECRET = "brain-system-secret"
BRAIN_QUEUE, BRAIN_PROCESSING, BRAIN_DEAD = system_queue_keys("brain")


class _Router:
    """A transport that answers per URL and records every call."""

    def __init__(self, codes=None):
        self.codes = dict(codes or {})
        self.received = []

    async def __call__(self, url, body, headers):
        code = self.codes.get(url, 200)
        self.received.append({"url": url, "body": body, "headers": dict(headers), "code": code})
        if isinstance(code, BaseException):
            raise code
        return FakeResponse(code)

    def to(self, url):
        return [item for item in self.received if item["url"] == url]


def _envelope(n=51):
    return build_envelope(
        "meeting.completed",
        {"meeting": {"id": n, "user_id": 17}},
        event_id=f"evt_{n:032d}",
    )


def _set_env(monkeypatch, *, legacy=True, targets=None, secrets=None):
    for key in (
        "VEXA_SYSTEM_WEBHOOK_URL",
        "VEXA_SYSTEM_WEBHOOK_SECRET",
        "VEXA_SYSTEM_WEBHOOK_TARGETS",
        "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS",
        "VEXA_SYSTEM_WEBHOOK_TIMEOUT_S",
    ):
        monkeypatch.delenv(key, raising=False)
    if legacy:
        monkeypatch.setenv("VEXA_SYSTEM_WEBHOOK_URL", WEBAPP_URL)
        monkeypatch.setenv("VEXA_SYSTEM_WEBHOOK_SECRET", WEBAPP_SECRET)
        monkeypatch.setenv("VEXA_SYSTEM_WEBHOOK_ALLOW_PRIVATE_HTTP", "true")
    if targets is not None:
        monkeypatch.setenv(
            "VEXA_SYSTEM_WEBHOOK_TARGETS",
            targets if isinstance(targets, str) else json.dumps(targets),
        )
    if secrets is not None:
        monkeypatch.setenv(
            "VEXA_SYSTEM_WEBHOOK_TARGET_SECRETS",
            secrets if isinstance(secrets, str) else json.dumps(secrets),
        )


BRAIN_TARGETS = [{"name": "brain", "url": BRAIN_URL}]
BRAIN_SECRETS = {"brain": BRAIN_SECRET}


# ── 1. the legacy target is unchanged ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_legacy_only_config_builds_the_same_single_sink_with_the_same_keys(
    monkeypatch, fake_redis,
):
    _set_env(monkeypatch)
    router = _Router()
    sink = build_system_webhook_from_env(fake_redis, transport=router)
    assert type(sink) is SystemWebhookSink
    assert sink.name == "default"
    assert (sink.retry_key, sink.processing_key, sink.dead_letter_key) == (
        "webhook:system:retry_queue",
        "webhook:system:retry_processing",
        "webhook:system:dead_letter",
    )
    assert (SYSTEM_RETRY_QUEUE_KEY, SYSTEM_PROCESSING_KEY, SYSTEM_DEAD_LETTER_KEY) == (
        sink.retry_key, sink.processing_key, sink.dead_letter_key,
    )


@pytest.mark.asyncio
async def test_legacy_target_wire_bytes_and_headers_are_unchanged(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router()
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    envelope = _envelope()
    await fanout.deliver(envelope, label="meeting:51")

    [legacy] = router.to(WEBAPP_URL)
    # The body is exactly json.dumps(envelope), as before this change.
    assert legacy["body"] == json.dumps(envelope).encode()
    headers = legacy["headers"]
    assert set(headers) == {
        "Content-Type", "Authorization", "X-Webhook-Signature", "X-Webhook-Timestamp",
    }
    assert headers["Authorization"] == f"Bearer {WEBAPP_SECRET}"
    assert headers["X-Webhook-Signature"] == sign_payload(
        legacy["body"], WEBAPP_SECRET, headers["X-Webhook-Timestamp"],
    )


def test_nothing_configured_is_still_no_sink(monkeypatch, fake_redis):
    _set_env(monkeypatch, legacy=False)
    monkeypatch.setenv("VEXA_SYSTEM_WEBHOOK_TIMEOUT_S", "NaN")  # ignored when nothing is configured
    assert build_system_webhook_from_env(fake_redis, transport=_Router()) is None


# ── 2. each target its own secret ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_each_target_gets_its_body_signed_with_its_own_secret(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router()
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    assert isinstance(fanout, SystemWebhookFanout)
    assert [s.name for s in fanout.sinks] == ["default", "brain"]

    envelope = _envelope()
    results = await fanout.deliver(envelope, label="meeting:51")
    assert [(name, r.status) for name, r in results] == [
        ("default", "delivered"), ("brain", "delivered"),
    ]
    [legacy] = router.to(WEBAPP_URL)
    [brain] = router.to(BRAIN_URL)
    assert brain["body"] == json.dumps(minimal_terminal_envelope(envelope)).encode()
    assert json.loads(brain["body"])["event_id"] == "evt_" + "0" * 30 + "51"
    assert verify_signature(brain["body"], brain["headers"], BRAIN_SECRET)
    assert not verify_signature(brain["body"], brain["headers"], WEBAPP_SECRET)
    assert verify_signature(legacy["body"], legacy["headers"], WEBAPP_SECRET)
    assert not verify_signature(legacy["body"], legacy["headers"], BRAIN_SECRET)


def test_targets_without_legacy_pair_are_allowed(monkeypatch, fake_redis):
    _set_env(monkeypatch, legacy=False, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    fanout = build_system_webhook_from_env(fake_redis, transport=_Router())
    assert [s.name for s in fanout.sinks] == ["brain"]


@pytest.mark.parametrize(
    "targets,secrets,match",
    [
        (BRAIN_TARGETS, None, "configured together"),
        (None, BRAIN_SECRETS, "configured together"),
        ("not json", BRAIN_SECRETS, "JSON list"),
        (BRAIN_TARGETS, "not json", "JSON object"),
        ([], BRAIN_SECRETS, "non-empty"),
        ([{"name": "Brain", "url": BRAIN_URL}], {"Brain": "x"}, "name must match"),
        ([{"name": "default", "url": BRAIN_URL}], {"default": "x"}, "reserved"),
        ([{"name": "brain"}], BRAIN_SECRETS, "needs a url"),
        ([{"name": "brain", "url": BRAIN_URL, "secret": "x"}], BRAIN_SECRETS, "unknown field"),
        (BRAIN_TARGETS * 2, BRAIN_SECRETS, "unique"),
        (BRAIN_TARGETS, {"brain": "s", "other": "t"}, "exactly the targets"),
        (BRAIN_TARGETS, {"brain": ""}, "non-empty secret"),
        ([{"name": "brain", "url": BRAIN_URL, "timeout_s": 0}], BRAIN_SECRETS, "timeout_s"),
        ([{"name": "brain", "url": BRAIN_URL, "allow_private_http": "yes"}], BRAIN_SECRETS, "boolean"),
    ],
)
def test_malformed_target_config_refuses_boot(monkeypatch, fake_redis, targets, secrets, match):
    _set_env(monkeypatch, targets=targets, secrets=secrets)
    with pytest.raises(RuntimeError, match=match):
        build_system_webhook_from_env(fake_redis, transport=_Router())


def test_a_secret_shared_between_targets_refuses_boot(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets={"brain": WEBAPP_SECRET})
    with pytest.raises(RuntimeError, match="its own secret"):
        build_system_webhook_from_env(fake_redis, transport=_Router())


def test_config_errors_never_echo_a_secret(monkeypatch, fake_redis):
    secret_text = '{"brain": "super-secret-value"'  # truncated JSON
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=secret_text)
    with pytest.raises(RuntimeError) as info:
        build_system_webhook_from_env(fake_redis, transport=_Router())
    assert "super-secret-value" not in str(info.value)
    assert info.value.__cause__ is None


def test_named_target_keeps_the_destination_rules(monkeypatch, fake_redis):
    _set_env(
        monkeypatch,
        targets=[{"name": "brain", "url": "http://brain.example/hooks/vexa-meetings"}],
        secrets=BRAIN_SECRETS,
    )
    with pytest.raises(ValueError, match="private HTTP"):
        build_system_webhook_from_env(fake_redis, transport=_Router())


# ── 3. a failing or slow target never delays or drops another ─────────────────────────────────


@pytest.mark.asyncio
async def test_a_failing_target_queues_only_in_its_own_lists(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router({BRAIN_URL: 503})
    fanout = build_system_webhook_from_env(fake_redis, transport=router)

    results = dict(await fanout.deliver(_envelope(), label="meeting:51"))
    assert results["default"].status == "delivered"
    assert results["brain"].status == "queued"
    assert await fake_redis.llen(SYSTEM_RETRY_QUEUE_KEY) == 0
    assert await fake_redis.llen(BRAIN_QUEUE) == 1
    queued = json.loads((await fake_redis.lrange(BRAIN_QUEUE, 0, -1))[0])
    assert queued["url"] == BRAIN_URL
    assert queued["webhook_secret"] == BRAIN_SECRET

    # The brain recovers: its own drain redelivers the SAME event, signed with ITS secret;
    # the webapp is not re-sent anything.
    router.codes[BRAIN_URL] = 200
    processed = await fanout.drain(now=time.time() + BACKOFF_SCHEDULE[0] + 1)
    assert processed == 1
    assert await fanout.retry_depth() == 0
    assert len(router.to(WEBAPP_URL)) == 1
    redelivered = router.to(BRAIN_URL)[-1]
    assert json.loads(redelivered["body"])["event_id"] == "evt_" + "0" * 30 + "51"
    assert verify_signature(redelivered["body"], redelivered["headers"], BRAIN_SECRET)


@pytest.mark.asyncio
async def test_an_exhausted_target_dead_letters_only_into_its_own_list(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router({BRAIN_URL: 503, WEBAPP_URL: 503})
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    t0 = time.time()
    await fanout.deliver(_envelope(), label="meeting:51")
    assert await fake_redis.llen(SYSTEM_RETRY_QUEUE_KEY) == 1
    assert await fake_redis.llen(BRAIN_QUEUE) == 1

    # Only the webapp recovers; the brain ages out.
    router.codes[WEBAPP_URL] = 200
    await fanout.drain(now=t0 + BACKOFF_SCHEDULE[0] + 1)
    assert await fake_redis.llen(SYSTEM_RETRY_QUEUE_KEY) == 0
    await fanout.drain(now=t0 + MAX_AGE_SECONDS + 1)
    assert await fake_redis.llen(BRAIN_DEAD) == 1
    [dead] = await fake_redis.lrange(BRAIN_DEAD, 0, -1)
    assert set(json.loads(dead)["payload"]["data"]) == {"meeting"}
    assert await fake_redis.llen(SYSTEM_DEAD_LETTER_KEY) == 0
    assert await fake_redis.llen(BRAIN_QUEUE) == 0


@pytest.mark.asyncio
async def test_a_slow_target_does_not_delay_another():
    release = asyncio.Event()
    webapp_received = asyncio.Event()
    calls = []

    async def transport(url, body, headers):
        calls.append(url)
        if url == BRAIN_URL:
            await release.wait()  # a broker that hangs until its timeout
        else:
            webapp_received.set()
        return FakeResponse(200)

    fanout = SystemWebhookFanout([
        SystemWebhookSink(
            url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=transport,
            allow_private_http=True,
        ),
        SystemWebhookSink(
            name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=transport,
        ),
    ])
    task = asyncio.create_task(fanout.deliver(_envelope(), label="meeting:51"))
    await asyncio.wait_for(webapp_received.wait(), timeout=1)
    assert not task.done()  # the brain is still hanging; the webapp already has its message
    release.set()
    results = dict(await asyncio.wait_for(task, timeout=1))
    assert results["default"].status == results["brain"].status == "delivered"


@pytest.mark.asyncio
async def test_a_target_that_raises_is_contained():
    router = _Router()

    class _Broken(SystemWebhookSink):
        async def deliver(self, envelope, *, label=""):
            raise RuntimeError("boom")

    fanout = SystemWebhookFanout([
        _Broken(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router),
        SystemWebhookSink(
            url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router, allow_private_http=True,
        ),
    ])
    results = dict(await fanout.deliver(_envelope(), label="meeting:51"))
    assert results["brain"].status == "failed"
    assert results["brain"].error == "RuntimeError"
    assert results["default"].status == "delivered"
    assert len(router.to(WEBAPP_URL)) == 1


@pytest.mark.asyncio
async def test_one_targets_drain_fault_does_not_stop_anothers_drain(fake_redis):
    router = _Router({WEBAPP_URL: 503})

    class _BrokenDrain(SystemWebhookSink):
        async def drain(self, *, now=None):
            raise RuntimeError("drain boom")

    fanout = SystemWebhookFanout([
        _BrokenDrain(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router,
                     redis=fake_redis),
        SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                          redis=fake_redis, allow_private_http=True),
    ])
    t0 = time.time()
    await fanout.deliver(_envelope(), label="meeting:51")
    router.codes[WEBAPP_URL] = 200
    with pytest.raises(RuntimeError, match="drain boom"):
        await fanout.drain(now=t0 + BACKOFF_SCHEDULE[0] + 1)
    assert await fake_redis.llen(SYSTEM_RETRY_QUEUE_KEY) == 0  # the webapp drained anyway


# ── 4. through the lifecycle callback ─────────────────────────────────────────────────────────


def test_lifecycle_completion_reaches_every_target_once():
    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=17, platform="google_meet", native_meeting_id="targets-meeting", data={},
    ))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid="sess-targets"))
    router = _Router({BRAIN_URL: 503})
    fanout = SystemWebhookFanout([
        SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                          allow_private_http=True),
        SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router),
    ])
    client = TestClient(
        create_app(open_callbacks=True, meeting_repo=repo, system_webhook_sink=fanout),
    )
    for status, ts in (("joining", "10:00"), ("active", "10:01"), ("completed", "10:02")):
        body = {
            "connection_id": "sess-targets",
            "status": status,
            "timestamp": f"2026-07-29T{ts}:00.000Z",
        }
        if status == "completed":
            body["completion_reason"] = "stopped"
        response = client.post("/bots/internal/callback/lifecycle", json=body)
        assert response.status_code == 200, response.text

    [legacy] = router.to(WEBAPP_URL)
    rows = router.to(BRAIN_URL)
    sc = [r for r in rows if json.loads(r["body"])["event_type"] == "meeting.status_change"]
    [started, brain] = [r for r in rows if not (json.loads(r["body"])["event_type"] == "meeting.status_change")]
    # every status the meeting moved to, as meeting.status_change
    assert sorted(json.loads(r["body"])["data"]["meeting"]["status"] for r in sc) == [
        "active", "completed", "joining"]
    assert json.loads(started["body"])["event_type"] == "meeting.started"
    legacy_body = json.loads(legacy["body"])
    brain_body = json.loads(brain["body"])
    assert legacy_body["event_type"] == brain_body["event_type"] == "meeting.completed"
    assert legacy_body["event_id"] == brain_body["event_id"]
    assert "data" in legacy_body["data"]["meeting"]  # the web app keeps the full body
    assert brain_body == minimal_terminal_envelope(legacy_body)
    assert verify_signature(brain["body"], brain["headers"], BRAIN_SECRET)


# ── 5. one target's slow sweep never delays another's retries (own loop per target) ───────────


@pytest.mark.asyncio
async def test_a_dead_targets_sweep_never_delays_anothers_retries(fake_redis):
    hang = asyncio.Event()  # never set: every brain POST hangs like a dead endpoint
    calls = []

    async def transport(url, body, headers):
        calls.append(url)
        if url == BRAIN_URL:
            await hang.wait()
        return FakeResponse(200)

    webapp = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=transport,
                               redis=fake_redis, allow_private_http=True)
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET,
                              transport=transport, redis=fake_redis)
    due = time.time() - BACKOFF_SCHEDULE[0] - 1  # enqueued long enough ago to be due now
    await RetryQueue(fake_redis, key=webapp.retry_key).enqueue(
        url=WEBAPP_URL, envelope=_envelope(1), webhook_secret=WEBAPP_SECRET, now=due,
    )
    for n in range(6):
        await RetryQueue(fake_redis, key=brain.retry_key).enqueue(
            url=BRAIN_URL, envelope=_envelope(10 + n), webhook_secret=BRAIN_SECRET, now=due,
        )

    tasks = [
        asyncio.create_task(run_system_drain_loop(brain, interval=0.01)),
        asyncio.create_task(run_system_drain_loop(webapp, interval=0.01)),
    ]
    try:
        async def _webapp_drained():
            while await fake_redis.llen(webapp.retry_key) or WEBAPP_URL not in calls:
                await asyncio.sleep(0.01)

        await asyncio.wait_for(_webapp_drained(), timeout=2)
        assert calls.count(BRAIN_URL) == 1  # the brain sweep is still stuck on its first entry
        assert await fake_redis.llen(brain.processing_key) == 1
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


# ── 6. system sends never hold up the customer webhook ────────────────────────────────────────


class _CustomerSink:
    def __init__(self):
        self._delivered = None
        self.events = []

    @property
    def delivered(self):
        # Created on first use inside the app's running loop, by whichever side gets there first.
        if self._delivered is None:
            self._delivered = asyncio.Event()
        return self._delivered

    async def deliver(self, url, envelope, secret=None, *, events_config=None, label="", **_):
        from vexa_meeting_api.events.webhooks.sink import DeliveryResult

        self.events.append(envelope["event_type"])
        if envelope["event_type"] == "meeting.completed":
            self.delivered.set()
        return DeliveryResult(status="delivered", status_code=200)


class _SlowSystem:
    """Holds its send open until the customer's meeting.completed has gone (or 2 s pass)."""

    def __init__(self, customer):
        self.customer = customer
        self.released_by_customer = None

    async def deliver(self, envelope, *, label=""):
        try:
            await asyncio.wait_for(self.customer.delivered.wait(), timeout=2)
            self.released_by_customer = True
        except asyncio.TimeoutError:
            self.released_by_customer = False
        return None


def test_a_slow_system_target_does_not_hold_up_the_customer_webhook():
    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=17, platform="google_meet", native_meeting_id="customer-first",
        data={"webhook_url": "https://customer.example/hook", "webhook_secret": "c-secret",
              "webhook_events": {"meeting.completed": True}},
    ))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid="sess-cust"))
    customer = _CustomerSink()
    system = _SlowSystem(customer)
    client = TestClient(create_app(
        open_callbacks=True, meeting_repo=repo,
        webhook_sink=customer, system_webhook_sink=system,
    ))
    for status, ts in (("joining", "10:00"), ("active", "10:01"), ("completed", "10:02")):
        body = {"connection_id": "sess-cust", "status": status,
                "timestamp": f"2026-07-29T{ts}:00.000Z"}
        if status == "completed":
            body["completion_reason"] = "stopped"
        response = client.post("/bots/internal/callback/lifecycle", json=body)
        assert response.status_code == 200, response.text

    assert "meeting.completed" in customer.events
    # Under the old order the system send ran first and the customer waited 2 s behind it.
    assert system.released_by_customer is True


# ── 7. per-target field allow-list ────────────────────────────────────────────

_SENSITIVE = {
    "share_grants": [{"token_hash": "sha256-SHARE-GRANT-HASH", "viewer_email": "viewer@example.com"}],
    "browser_session": {"profile_path": "/var/lib/vexa/BROWSER-SESSION-PATH"},
    "viewers": ["viewer2@example.com"],
    "calendar_invite": "BEGIN:VCALENDAR RAW-INVITE",
    "bot_logs": ["BOT-LOG-LINE"],
    "join_screenshot": "s3://bucket/JOIN-SCREENSHOT.png",
    "webhook_url": "https://customer.example/hook",
    "segments_captured": 42,
    "transcription_language": {"language": "de", "allowed_languages": ["de", "en"],
                               "source": "meeting"},
}
_SENSITIVE_MARKERS = (
    "SHARE-GRANT-HASH", "viewer@example.com", "viewer2@example.com", "BROWSER-SESSION-PATH",
    "RAW-INVITE", "BOT-LOG-LINE", "JOIN-SCREENSHOT", "customer.example",
    "constructed_meeting_url", "allowed_languages", "updated_at",
)


_RICH_STATUS = {"meeting.completed": "completed", "bot.failed": "failed",
                "meeting.started": "active"}


def _rich_envelope(event_type="meeting.completed"):
    return build_envelope(
        event_type,
        {
            "meeting": {
                "id": 77,
                "user_id": 17,
                "platform": "google_meet",
                "native_meeting_id": "abc-defg-hij",
                "constructed_meeting_url": "https://meet.google.com/abc-defg-hij",
                "status": _RICH_STATUS[event_type],
                "completion_reason": "stopped" if event_type == "meeting.completed" else None,
                "failure_stage": "active" if event_type == "bot.failed" else None,
                "billing_treatment": "metered",
                "service_provenance": {
                    "bot_admitted_at": "2026-07-29T10:01:00Z",
                    "bot_departed_at": "2026-07-29T10:12:00Z",
                    "bot_outcome": "served",
                    "transcription_provider": "vexa",
                    "transcription_outcome": "served",
                    "lifecycle_contract_version": "2026-07-28",
                    "extra_future_field": "DROP-ME",
                },
                "start_time": "2026-07-29T10:00:00+00:00",
                "end_time": "2026-07-29T10:12:00+00:00",
                "data": dict(_SENSITIVE),
                "created_at": "2026-07-29T09:59:00+00:00",
                "updated_at": "2026-07-29T10:12:00+00:00",
            },
        },
        event_id="evt_" + "7" * 32,
    )


def _golden_minimal(envelope):
    return {
        "event_id": "evt_" + "7" * 32,
        "event_type": envelope["event_type"],
        "api_version": envelope["api_version"],
        "created_at": envelope["created_at"],
        "data": {
            "meeting": {
                "id": 77,
                "user_id": 17,
                "platform": "google_meet",
                "native_meeting_id": "abc-defg-hij",
                "status": envelope["data"]["meeting"]["status"],
                "start_time": "2026-07-29T10:00:00+00:00",
                "end_time": "2026-07-29T10:12:00+00:00",
                "billing_treatment": "metered",
                "created_at": "2026-07-29T09:59:00+00:00",
                "completion_reason": envelope["data"]["meeting"]["completion_reason"],
                "failure_stage": envelope["data"]["meeting"]["failure_stage"],
                "segments_captured": 42,
                "transcription_language": "de",
                "service_provenance": {
                    "bot_admitted_at": "2026-07-29T10:01:00Z",
                    "bot_departed_at": "2026-07-29T10:12:00Z",
                    "transcription_provider": "vexa",
                    "transcription_outcome": "served",
                    "lifecycle_contract_version": "2026-07-28",
                    "bot_outcome": "served",
                },
            },
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type", ["meeting.completed", "bot.failed"])
async def test_golden_bodies_per_target(monkeypatch, fake_redis, event_type):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router()
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    envelope = _rich_envelope(event_type)
    await fanout.deliver(envelope, label="meeting:77")

    [legacy] = router.to(WEBAPP_URL)
    [brain] = router.to(BRAIN_URL)
    # default target: today's body, byte for byte (meeting.data included — the web app's contract)
    assert legacy["body"] == json.dumps(envelope).encode()
    # named target: exactly the allow-list, nothing else
    assert json.loads(brain["body"]) == _golden_minimal(envelope)
    assert brain["body"] == json.dumps(_golden_minimal(envelope)).encode()
    for marker in _SENSITIVE_MARKERS + ("DROP-ME",):
        assert marker.encode() not in brain["body"], marker
    assert verify_signature(brain["body"], brain["headers"], BRAIN_SECRET)


@pytest.mark.asyncio
async def test_named_targets_retry_queue_holds_only_the_allow_list(monkeypatch, fake_redis):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router({BRAIN_URL: 503})
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    envelope = _rich_envelope()
    await fanout.deliver(envelope, label="meeting:77")
    [raw] = await fake_redis.lrange(BRAIN_QUEUE, 0, -1)
    for marker in _SENSITIVE_MARKERS:
        assert marker not in raw, marker
    assert json.loads(raw)["payload"] == _golden_minimal(envelope)

    router.codes[BRAIN_URL] = 200
    await fanout.drain(now=time.time() + BACKOFF_SCHEDULE[0] + 1)
    redelivered = router.to(BRAIN_URL)[-1]["body"]
    assert json.loads(redelivered) == _golden_minimal(envelope)


def test_structured_values_are_dropped_not_passed_through():
    envelope = _rich_envelope()
    envelope["data"]["meeting"]["status"] = {"nested": "BOT-LOG-LINE"}
    envelope["data"]["meeting"]["user_id"] = True
    envelope["data"]["meeting"]["service_provenance"]["transcription_outcome"] = ["x"]
    projected = minimal_terminal_envelope(envelope)
    meeting = projected["data"]["meeting"]
    assert meeting["status"] is None
    assert meeting["user_id"] is None
    assert meeting["service_provenance"]["transcription_outcome"] is None
    assert "BOT-LOG-LINE" not in json.dumps(projected)


def test_unresolved_provenance_stays_null():
    envelope = _rich_envelope()
    envelope["data"]["meeting"]["service_provenance"] = None
    assert minimal_terminal_envelope(envelope)["data"]["meeting"]["service_provenance"] is None


def test_lifecycle_path_never_sends_meeting_data_to_a_named_target():
    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=17, platform="google_meet", native_meeting_id="leak-check",
        data=dict(_SENSITIVE),
    ))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid="sess-leak"))
    router = _Router()
    fanout = SystemWebhookFanout([
        SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                          allow_private_http=True),
        SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router),
    ])
    client = TestClient(
        create_app(open_callbacks=True, meeting_repo=repo, system_webhook_sink=fanout),
    )
    for status, ts in (("joining", "10:00"), ("active", "10:01"), ("completed", "10:02")):
        body = {"connection_id": "sess-leak", "status": status,
                "timestamp": f"2026-07-29T{ts}:00.000Z"}
        if status == "completed":
            body["completion_reason"] = "stopped"
        assert client.post("/bots/internal/callback/lifecycle", json=body).status_code == 200
    [legacy] = router.to(WEBAPP_URL)
    rows = router.to(BRAIN_URL)
    sc = [r for r in rows if json.loads(r["body"])["event_type"] == "meeting.status_change"]
    [started, brain] = [r for r in rows if not (json.loads(r["body"])["event_type"] == "meeting.status_change")]
    assert len(sc) == 3
    assert b"BOT-LOG-LINE" in legacy["body"]  # unchanged web app body
    for sent in (*sc, started, brain):
        for marker in ("SHARE-GRANT-HASH", "viewer@example.com", "BROWSER-SESSION-PATH",
                       "RAW-INVITE", "BOT-LOG-LINE", "JOIN-SCREENSHOT", "customer.example",
                       "allowed_languages"):
            assert marker.encode() not in sent["body"], marker
        body = json.loads(sent["body"])
        assert set(body) == {"event_id", "event_type", "api_version", "created_at", "data"}
        assert set(body["data"]) == {"meeting"}
        assert set(body["data"]["meeting"]) == _NAMED_MEETING_KEYS
    assert json.loads(started["body"])["data"]["meeting"]["transcription_language"] == "de"


@pytest.mark.asyncio
async def test_a_full_entry_left_by_an_older_build_is_reprojected_before_any_use(fake_redis):
    """An entry queued before the allow-list existed carries full meeting.data. The named target's
    drain must project it again before it is sent, re-queued or dead-lettered."""
    router = _Router()
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET,
                              transport=router, redis=fake_redis)
    envelope = _rich_envelope()
    t0 = time.time()
    queue = RetryQueue(fake_redis, key=brain.retry_key)
    await queue.enqueue(url=BRAIN_URL, envelope=envelope, webhook_secret=BRAIN_SECRET,
                        now=t0 - BACKOFF_SCHEDULE[0] - 1)            # due: delivered
    await queue.enqueue(url=BRAIN_URL, envelope=envelope, webhook_secret=BRAIN_SECRET, now=t0)
    await queue.enqueue(url=BRAIN_URL, envelope=envelope, webhook_secret=BRAIN_SECRET,
                        now=t0 - MAX_AGE_SECONDS - 10)               # aged out: dead-lettered

    await brain.drain(now=t0)

    [sent] = router.to(BRAIN_URL)
    assert json.loads(sent["body"]) == _golden_minimal(envelope)
    assert verify_signature(sent["body"], sent["headers"], BRAIN_SECRET)
    stored = await fake_redis.lrange(brain.retry_key, 0, -1) + await fake_redis.lrange(
        brain.dead_letter_key, 0, -1)
    assert len(stored) == 2
    for raw in stored:
        for marker in _SENSITIVE_MARKERS:
            assert marker not in raw, marker
        assert json.loads(raw)["payload"] == _golden_minimal(envelope)


@pytest.mark.asyncio
async def test_the_default_target_drain_still_resends_its_stored_body_unchanged(fake_redis):
    router = _Router()
    webapp = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                               redis=fake_redis, allow_private_http=True)
    envelope = _rich_envelope()
    await RetryQueue(fake_redis, key=webapp.retry_key).enqueue(
        url=WEBAPP_URL, envelope=envelope, webhook_secret=WEBAPP_SECRET,
        now=time.time() - BACKOFF_SCHEDULE[0] - 1,
    )
    await webapp.drain()
    [sent] = router.to(WEBAPP_URL)
    assert sent["body"] == json.dumps(envelope).encode()


# ── 8. a named target sees the meeting while it runs; six more guarded fields ─────────────────

_NAMED_MEETING_KEYS = {
    "id", "user_id", "platform", "native_meeting_id", "status", "start_time", "end_time",
    "billing_treatment", "created_at", "completion_reason", "failure_stage",
    "segments_captured", "transcription_language", "service_provenance",
}
_NAMED_PROVENANCE_KEYS = {
    "bot_admitted_at", "bot_departed_at", "transcription_provider", "transcription_outcome",
    "lifecycle_contract_version", "bot_outcome",
}


def _lifecycle_run(sink, *, session="sess-live", terminal="completed", data=None):
    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=17, platform="google_meet", native_meeting_id="live-" + session,
        data=dict(data or {}),
    ))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid=session))
    client = TestClient(create_app(open_callbacks=True, meeting_repo=repo, system_webhook_sink=sink))
    for status, ts in (("joining", "10:00"), ("active", "10:01"), (terminal, "10:02")):
        body = {"connection_id": session, "status": status,
                "timestamp": f"2026-07-29T{ts}:00.000Z"}
        if status == "completed":
            body["completion_reason"] = "stopped"
        if status == "failed":
            body["reason"] = "browser crashed"
        assert client.post("/bots/internal/callback/lifecycle", json=body).status_code == 200
    return client


def test_started_reaches_a_named_target_once_and_never_the_legacy_target():
    router = _Router()
    fanout = SystemWebhookFanout([
        SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                          allow_private_http=True),
        SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router),
    ])
    client = _lifecycle_run(fanout)

    assert [json.loads(r["body"])["event_type"] for r in router.to(WEBAPP_URL)] == [
        "meeting.completed",
    ]
    all_events = [json.loads(r["body"]) for r in router.to(BRAIN_URL)]
    assert sorted(b["data"]["meeting"]["status"] for b in all_events
                  if b["event_type"] == "meeting.status_change") == ["active", "completed", "joining"]
    brain_events = [b for b in all_events if b["event_type"] != "meeting.status_change"]
    assert [b["event_type"] for b in brain_events] == ["meeting.started", "meeting.completed"]
    started_sent = [r for r in router.to(BRAIN_URL) if not (json.loads(r["body"])["event_type"] == "meeting.status_change")][0]
    assert verify_signature(started_sent["body"], started_sent["headers"], BRAIN_SECRET)
    assert not verify_signature(started_sent["body"], started_sent["headers"], WEBAPP_SECRET)
    # the same event the customer's typed webhook carries, projected: same id, no status_change
    [typed_started] = [e for e in client.app.state.typed_webhooks
                       if e["event_type"] == "meeting.started"]
    assert json.loads(started_sent["body"]) == minimal_terminal_envelope(typed_started)
    started = brain_events[0]
    assert set(started["data"]) == {"meeting"}
    assert started["data"]["meeting"]["status"] == "active"
    assert started["data"]["meeting"]["completion_reason"] is None
    assert started["data"]["meeting"]["segments_captured"] is None
    assert started["event_id"] != brain_events[1]["event_id"]


def test_a_legacy_only_deployment_makes_no_call_on_started():
    router = _Router()
    legacy = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                               allow_private_http=True)
    calls = []
    original = legacy.deliver

    async def recording(envelope, *, label=""):
        calls.append(envelope["event_type"])
        return await original(envelope, label=label)

    legacy.deliver = recording
    _lifecycle_run(legacy)
    assert calls == ["meeting.completed"]
    assert [json.loads(r["body"])["event_type"] for r in router.received] == ["meeting.completed"]


@pytest.mark.asyncio
async def test_started_is_suppressed_by_the_legacy_sink_and_other_events_by_both():
    router = _Router()
    legacy = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=router,
                               allow_private_http=True)
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=router)
    assert (await legacy.deliver(_rich_envelope("meeting.started"))).status == "suppressed"
    assert (await brain.deliver(_rich_envelope("meeting.started"))).status == "delivered"
    other = build_envelope("meeting.status_change", {"meeting": {"id": 1}})
    assert (await legacy.deliver(other)).status == "suppressed"
    assert (await brain.deliver(other)).status == "suppressed"
    assert len(router.received) == 1
    assert SystemWebhookFanout([legacy, brain]).event_types == {
        "meeting.started", "meeting.completed", "bot.failed", "meeting.status_change",
    }
    assert legacy.event_types == {"meeting.completed", "bot.failed"}


@pytest.mark.asyncio
async def test_a_failed_started_send_retries_only_from_the_named_targets_own_queue(
    monkeypatch, fake_redis,
):
    _set_env(monkeypatch, targets=BRAIN_TARGETS, secrets=BRAIN_SECRETS)
    router = _Router({BRAIN_URL: 503})
    fanout = build_system_webhook_from_env(fake_redis, transport=router)
    envelope = _rich_envelope("meeting.started")
    await fanout.deliver(envelope, label="meeting:77")
    assert router.to(WEBAPP_URL) == []
    assert await fake_redis.llen(SYSTEM_RETRY_QUEUE_KEY) == 0
    [raw] = await fake_redis.lrange(BRAIN_QUEUE, 0, -1)
    assert json.loads(raw)["payload"] == _golden_minimal(envelope)
    router.codes[BRAIN_URL] = 200
    await fanout.drain(now=time.time() + BACKOFF_SCHEDULE[0] + 1)
    assert json.loads(router.to(BRAIN_URL)[-1]["body"]) == _golden_minimal(envelope)


@pytest.mark.parametrize("event_type", ["meeting.started", "meeting.completed", "bot.failed"])
def test_the_six_new_fields_have_their_types(event_type):
    meeting = minimal_terminal_envelope(_rich_envelope(event_type))["data"]["meeting"]
    assert set(meeting) == _NAMED_MEETING_KEYS
    assert set(meeting["service_provenance"]) == _NAMED_PROVENANCE_KEYS
    assert meeting["created_at"] == "2026-07-29T09:59:00+00:00"
    assert type(meeting["segments_captured"]) is int and meeting["segments_captured"] == 42
    assert meeting["transcription_language"] == "de"
    assert meeting["service_provenance"]["bot_outcome"] == "served"
    assert meeting["completion_reason"] == ("stopped" if event_type == "meeting.completed" else None)
    assert meeting["failure_stage"] == ("active" if event_type == "bot.failed" else None)


@pytest.mark.parametrize("event_type", ["meeting.started", "meeting.completed", "bot.failed"])
def test_projecting_twice_changes_nothing(event_type):
    once = minimal_terminal_envelope(_rich_envelope(event_type))
    assert minimal_terminal_envelope(once) == once
    assert json.dumps(minimal_terminal_envelope(once)) == json.dumps(once)


def test_absent_sources_become_null_with_every_key_still_present():
    envelope = build_envelope("meeting.completed", {"meeting": {"id": 5}},
                              event_id="evt_" + "5" * 32)
    meeting = minimal_terminal_envelope(envelope)["data"]["meeting"]
    assert set(meeting) == _NAMED_MEETING_KEYS
    assert meeting == {**{key: None for key in _NAMED_MEETING_KEYS}, "id": 5}
    envelope["data"]["meeting"]["service_provenance"] = {}
    provenance = minimal_terminal_envelope(envelope)["data"]["meeting"]["service_provenance"]
    assert provenance == {key: None for key in _NAMED_PROVENANCE_KEYS}
    assert minimal_terminal_envelope({})["data"]["meeting"]["segments_captured"] is None


@pytest.mark.parametrize("stored, code", [
    ({"language": "de", "allowed_languages": ["de", "en"], "source": "meeting"}, "de"),
    ({"language": "yue", "allowed_languages": [], "source": "account"}, "yue"),
    ({"language": None, "allowed_languages": [], "source": "auto"}, None),
    ({"allowed_languages": ["de", "en"], "source": "history"}, None),
    ("en", "en"),
    ({"language": {"language": "de"}}, None),
    ({"language": "Ada Lovelace"}, None),
    ({"language": "DE"}, None),
    ({"language": "de\n"}, None),
    (["de"], None),
    (None, None),
])
def test_a_language_block_becomes_one_code(stored, code):
    envelope = _rich_envelope()
    envelope["data"]["meeting"]["data"]["transcription_language"] = stored
    projected = minimal_terminal_envelope(envelope)
    assert projected["data"]["meeting"]["transcription_language"] == code
    assert "allowed_languages" not in json.dumps(projected)
    assert '"source"' not in json.dumps(projected)


_HOSTILE = ("Ada Lovelace", "ada@example.com", "we agreed to buy the company for ten million",
            "https://meet.example/x?token=SECRET-TOKEN", "lovelace", "served ", "42",
            {"name": "Ada Lovelace"}, ["ada@example.com"], True, 4.2, -1)


@pytest.mark.parametrize("hostile", _HOSTILE, ids=repr)
@pytest.mark.parametrize("event_type", ["meeting.started", "meeting.completed", "bot.failed"])
def test_personal_text_in_every_new_source_field_leaks_nothing(hostile, event_type):
    """A name, an email, a sentence or a tokened URL placed in every source the six new fields
    read from: every one of the six comes out null, and the text is nowhere in the body."""
    envelope = _rich_envelope(event_type)
    meeting = envelope["data"]["meeting"]
    meeting["created_at"] = hostile
    meeting["completion_reason"] = hostile
    meeting["failure_stage"] = hostile
    meeting["service_provenance"]["bot_outcome"] = hostile
    meeting["data"]["segments_captured"] = hostile
    meeting["data"]["transcription_language"] = hostile
    # and the same text where no allow-listed field reads at all
    meeting["title"] = hostile
    meeting["participants"] = [hostile]
    meeting["data"]["transcript"] = hostile
    envelope["data"]["transcript"] = hostile
    envelope["data"]["status_change"] = {"reason": hostile}

    projected = minimal_terminal_envelope(envelope)
    block = projected["data"]["meeting"]
    for key in ("created_at", "completion_reason", "failure_stage", "segments_captured",
                "transcription_language"):
        assert block[key] is None, key
    assert block["service_provenance"]["bot_outcome"] is None
    assert set(projected["data"]) == {"meeting"}
    assert set(block) == _NAMED_MEETING_KEYS
    wire = json.dumps(projected)
    # (a bare string of 2-3 lower-case letters IS a language code by definition, so the
    # language guard cannot tell such a string from one; nothing longer or differently shaped passes)
    for text in ("Ada", "ada", "lovelace", "example.com", "ten million", "SECRET-TOKEN",
                 "meet.example"):
        assert text not in wire, text
    # the rest of the allow-list is untouched by the hostile values
    clean = minimal_terminal_envelope(_rich_envelope(event_type))["data"]["meeting"]
    for key in ("id", "user_id", "platform", "native_meeting_id", "status", "start_time",
                "end_time", "billing_treatment"):
        assert block[key] == clean[key]


def test_a_language_block_holding_personal_text_in_a_dict_is_dropped():
    envelope = _rich_envelope()
    envelope["data"]["meeting"]["data"]["transcription_language"] = {
        "language": "de", "allowed_languages": ["Ada Lovelace"], "source": "ada@example.com",
        "note": "private",
    }
    wire = json.dumps(minimal_terminal_envelope(envelope))
    assert '"transcription_language": "de"' in wire
    for text in ("Ada", "example.com", "private"):
        assert text not in wire


def test_the_closed_vocabularies_match_the_lifecycle_enums():
    from vexa_meeting_api.bots.lifecycle.status import CompletionReason, FailureStage
    from vexa_meeting_api.events.webhooks.system import envelope as system

    from vexa_meeting_api.bots.lifecycle.occurrence import START_FAILED

    assert START_FAILED == "start_failed"
    assert system.COMPLETION_REASONS == {reason.value for reason in CompletionReason} | {
        START_FAILED}
    envelope = _rich_envelope("bot.failed")
    envelope["data"]["meeting"]["completion_reason"] = START_FAILED
    assert minimal_terminal_envelope(envelope)["data"]["meeting"]["completion_reason"] == (
        "start_failed")
    assert system.FAILURE_STAGES == {stage.value for stage in FailureStage}
    assert system.BOT_OUTCOMES == {"never_admitted", "failed", "served"}


@pytest.mark.parametrize("evidence, told", [
    ({"reason": "platform_join_refused", "detail": "zoom_requires_rtms: private words"}, "platform_join_refused"),
    ({"reason": "awaiting_admission_rejected", "detail": "private words"}, "awaiting_admission_rejected"),
    ("platform_join_refused", "awaiting_admission_rejected"),
    (None, "awaiting_admission_rejected"),
])
def test_a_named_target_is_told_a_platforms_refusal_from_a_persons(evidence, told):
    envelope = _rich_envelope("bot.failed")
    meeting = envelope["data"]["meeting"]
    meeting["completion_reason"] = "awaiting_admission_rejected"
    meeting["data"]["join_evidence"] = evidence
    projected = minimal_terminal_envelope(envelope)
    assert projected["data"]["meeting"]["completion_reason"] == told
    assert "private words" not in json.dumps(projected)
    assert minimal_terminal_envelope(projected) == projected
    assert meeting["completion_reason"] == "awaiting_admission_rejected"   # what everybody else gets


def test_bad_timestamps_and_counts_are_null():
    envelope = _rich_envelope()
    meeting = envelope["data"]["meeting"]
    for value in ("yesterday", "2026-07-29", "2026-07-29T09:59:00Z" + "x" * 40, 1753783140, None):
        meeting["created_at"] = value
        projected = minimal_terminal_envelope(envelope)["data"]["meeting"]["created_at"]
        assert projected == ("2026-07-29" if value == "2026-07-29" else None), value
    meeting["created_at"] = "2026-07-29T09:59:00Z"
    assert minimal_terminal_envelope(envelope)["data"]["meeting"]["created_at"] == (
        "2026-07-29T09:59:00Z")
    for value in (True, False, -1, 1.5, "7", [7]):
        meeting["data"]["segments_captured"] = value
        assert minimal_terminal_envelope(envelope)["data"]["meeting"]["segments_captured"] is None
    meeting["data"]["segments_captured"] = 0
    assert minimal_terminal_envelope(envelope)["data"]["meeting"]["segments_captured"] == 0


def test_lifecycle_run_fills_the_new_fields_on_completed_and_failed():
    for terminal in ("completed", "failed"):
        router = _Router()
        brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET,
                                  transport=router)
        _lifecycle_run(brain, session="sess-" + terminal, terminal=terminal, data={
            "transcription_language": {"language": "de", "allowed_languages": ["de", "en"],
                                       "source": "meeting"},
            "bot_name": "Notes for Ada Lovelace",
        })
        rows = [json.loads(r["body"]) for r in router.to(BRAIN_URL)]
        assert sorted(e["data"]["meeting"]["status"] for e in rows
                      if e["event_type"] == "meeting.status_change") == sorted(["joining", "active", terminal])
        started, final = [e for e in rows if e["event_type"] != "meeting.status_change"]
        assert started["event_type"] == "meeting.started"
        assert final["event_type"] == ("meeting.completed" if terminal == "completed"
                                       else "bot.failed")
        block = final["data"]["meeting"]
        assert set(block) == _NAMED_MEETING_KEYS
        assert block["created_at"] == "2026-06-20T09:00:00Z"
        assert block["transcription_language"] == "de"
        assert block["completion_reason"] == ("stopped" if terminal == "completed" else None)
        assert block["failure_stage"] == (None if terminal == "completed" else "active")
        for sent in router.to(BRAIN_URL):
            assert b"Ada" not in sent["body"] and b"browser crashed" not in sent["body"]


# ── 9. the customer's and the legacy target's bytes are those of the previous build ────────────────


def test_customer_and_legacy_wire_bytes_are_identical_to_the_previous_build():
    from pathlib import Path

    from doubles.webhook_wire_scenario import run_scenario

    golden = json.loads(
        (FIXTURES / "webhook-wire-golden.json").read_text(),
    )
    now = run_scenario()
    assert now["statuses"] == golden["statuses"] == [200] * 9
    assert len(golden["customer"]) == 15 and len(golden["legacy"]) == 3
    assert now["customer"] == golden["customer"]      # every customer body, byte for byte, in order
    assert now["legacy"] == golden["legacy"]          # the web app's bodies, byte for byte
    # the named target: the two terminal events it had, plus the two starts
    assert [json.loads(b)["event_type"] for b in golden["named"]] == [
        "meeting.completed", "bot.failed", "meeting.completed"]
    # ... plus a status_change for every status of each run
    sc = [json.loads(b) for b in now["named"] if json.loads(b)["event_type"] == "meeting.status_change"]
    typed = [b for b in now["named"] if json.loads(b)["event_type"] != "meeting.status_change"]
    assert sorted(e["data"]["meeting"]["status"] for e in sc) == sorted(
        ["joining", "active", "completed", "joining", "active", "failed", "joining", "active", "completed"])
    assert [json.loads(b)["event_type"] for b in typed] == [
        "meeting.started", "meeting.completed", "meeting.started", "bot.failed",
        "meeting.started", "meeting.completed"]
    # the third run has its provider frozen at spawn, so provenance resolves: bot_outcome on the wire
    served = json.loads(typed[5])["data"]["meeting"]
    assert set(served["service_provenance"]) == _NAMED_PROVENANCE_KEYS
    assert served["service_provenance"]["bot_outcome"] == "served"
    assert json.loads(golden["named"][2])["data"]["meeting"]["service_provenance"] is not None
    assert '"bot_outcome": "served"' in golden["legacy"][2]
    for body in now["named"]:
        assert "Ada" not in body and "allowed_languages" not in body
    # every field the named target had keeps its value; the change only adds keys
    for before, after in zip(golden["named"], typed[1::2]):
        before, after = json.loads(before), json.loads(after)
        assert {k: after[k] for k in before if k != "data"} == {
            k: before[k] for k in before if k != "data"}
        for key, value in before["data"]["meeting"].items():
            if key == "service_provenance" and value is not None:
                for name, fact in value.items():
                    assert after["data"]["meeting"][key][name] == fact, name
            else:
                assert after["data"]["meeting"][key] == value, key


# ── 10. the start never holds up the live status or the bot's answer ──────────────────────────


class _TimedTarget:
    """A named target's transport: waits ``delay`` s, then answers ``code`` (or raises it)."""

    def __init__(self, order, delay=0.0, code=200):
        self.order, self.delay, self.code = order, delay, code
        self.bodies = []

    async def __call__(self, url, body, headers):
        event = json.loads(body)["event_type"]
        self.order.append("target-called:" + event)
        await asyncio.sleep(self.delay)
        self.order.append("target-answered:" + event)
        self.bodies.append(body)
        if isinstance(self.code, BaseException):
            raise self.code
        return FakeResponse(self.code)


class _StatusBus:
    """The Redis surface the callback publishes live status on; records the order."""

    def __init__(self, order):
        self.order = order

    async def publish(self, channel, message):
        if channel.startswith("bm:meeting:"):
            self.order.append("published:" + json.loads(message)["payload"]["status"])
        return 0

    def __getattr__(self, name):
        async def _noop(*args, **kwargs):
            return None
        return _noop


def _live_app(transport, order, session):
    repo = InMemoryMeetingRepo()
    meeting = asyncio.run(repo.create_meeting(
        user_id=17, platform="google_meet", native_meeting_id="live-" + session, data={}))
    asyncio.run(repo.create_session(meeting_id=meeting["id"], session_uid=session))
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET,
                              transport=transport)
    return create_app(open_callbacks=True, meeting_repo=repo, redis=_StatusBus(order),
                      system_webhook_sink=brain)


def _post(client, session, status, ts, **extra):
    return client.post("/bots/internal/callback/lifecycle", json={
        "connection_id": session, "status": status,
        "timestamp": f"2026-07-29T{ts}:00.000Z", **extra})


def test_active_publishes_and_answers_without_waiting_for_a_hanging_named_target():
    order = []
    target = _TimedTarget(order, delay=1.0)      # holds every send open for a full second
    with TestClient(_live_app(target, order, "sess-hang")) as client:
        assert _post(client, "sess-hang", "joining", "10:00").status_code == 200
        began = time.monotonic()
        response = _post(client, "sess-hang", "active", "10:01")
        took = time.monotonic() - began
        answered_at = list(order)
        assert response.status_code == 200
        assert took < 0.5, took                               # never the target's 1 s
        assert "published:active" in answered_at              # the live frame is out
        assert "target-answered:meeting.started" not in answered_at   # the target still hangs
        deadline = time.monotonic() + 5
        while len(target.bodies) < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
    # … and the start is still delivered, once, when the target answers (with the joining and
    # active status_change, which hung the same way and held up nothing either)
    assert sorted(json.loads(b)["event_type"] for b in target.bodies) == [
        "meeting.started", "meeting.status_change", "meeting.status_change"]
    assert order.index("published:active") < order.index("target-answered:meeting.started")
    assert order.count("target-called:meeting.started") == 1


@pytest.mark.parametrize("fault", [503, RuntimeError("target down"), asyncio.TimeoutError()],
                         ids=["503", "raises", "times-out"])
def test_a_failing_named_target_does_not_fail_active(fault):
    order = []
    target = _TimedTarget(order, code=fault)
    with TestClient(_live_app(target, order, "sess-fault")) as client:
        assert _post(client, "sess-fault", "joining", "10:00").status_code == 200
        response = _post(client, "sess-fault", "active", "10:01")
        assert response.status_code == 200 and response.json().get("status") != "error"
        deadline = time.monotonic() + 5
        while "target-answered:meeting.started" not in order and time.monotonic() < deadline:
            time.sleep(0.02)
        assert "published:active" in order
        assert order.count("target-called:meeting.started") == 1
        # the meeting goes on: a later terminal event is still accepted
        target.code = 200
        assert _post(client, "sess-fault", "completed", "10:02",
                     completion_reason="stopped").status_code == 200
    assert "target-answered:meeting.completed" in order


def test_terminal_events_still_wait_for_the_system_target_before_publishing():
    order = []
    target = _TimedTarget(order, delay=0.0)
    with TestClient(_live_app(target, order, "sess-term")) as client:
        _post(client, "sess-term", "joining", "10:00")
        _post(client, "sess-term", "active", "10:01")
        deadline = time.monotonic() + 5
        while not target.bodies and time.monotonic() < deadline:
            time.sleep(0.02)
        target.delay = 0.3
        began = time.monotonic()
        assert _post(client, "sess-term", "completed", "10:02",
                     completion_reason="stopped").status_code == 200
        took = time.monotonic() - began
    assert took >= 0.3, took                     # the answer waited for the terminal send
    assert order.index("target-answered:meeting.completed") < order.index("published:completed")
