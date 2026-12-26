"""A named system target knows of a meeting from POST /bots on, not from the moment it starts.

The operator's named targets (VEXA_SYSTEM_WEBHOOK_TARGETS) receive ``meeting.status_change`` for
the three statuses before ACTIVE: ``requested`` (sent by POST /bots once the row and its workload
exist), ``joining`` and ``awaiting_admission`` (sent by the lifecycle callback). Each carries the
same allow-listed meeting block as the start and the terminals (id, user_id, platform, native id,
status, created_at). None of it is ever on the bot's path: the 201 and the callback's answer never
wait for a target, and no target fault reaches the caller. The legacy URL target and the
customer's own webhook receive exactly what they did before.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks.system.events import PRE_ACTIVE_STATUSES, STATUS_CHANGE_STATUSES
from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
from vexa_meeting_api.events.webhooks import WebhookSink
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.events.webhooks.system.envelope import minimal_terminal_envelope
from vexa_meeting_api.events.webhooks.system.targets import system_queue_keys
from vexa_meeting_api.events.webhooks.signing import verify_signature

from doubles.pytest_fixtures import FakeResponse

USER = 17
SECRET = "test-admin-token"
WEBAPP_URL = "http://webapp:3000/api/hooks/meeting-completed"
WEBAPP_SECRET = "webapp-system-secret"
BRAIN_URL = "https://brain.example/hooks/vexa-meetings"
BRAIN_SECRET = "brain-system-secret"
CUSTOMER_URL = "https://hooks.customer.example/vexa"
ENVELOPE_MEETING = ("id", "user_id", "platform", "native_meeting_id", "status", "created_at")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")


class _Target:
    """A transport per URL: optional delay, then a code (or raises it). Records every body."""

    def __init__(self, delay=0.0, code=200):
        self.delay, self.code = delay, code
        self.received = []

    async def __call__(self, url, body, headers):
        await asyncio.sleep(self.delay)
        self.received.append({"url": url, "body": body, "headers": dict(headers),
                              "at": time.monotonic()})
        if isinstance(self.code, BaseException):
            raise self.code
        return FakeResponse(self.code)

    def to(self, url):
        return [r for r in self.received if r["url"] == url]

    def events(self, url):
        return [json.loads(r["body"]) for r in self.to(url)]


def _fanout(transport):
    return SystemWebhookFanout([
        SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=transport,
                          allow_private_http=True),
        SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=transport),
    ])


def _wait(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        time.sleep(0.01)
    return predicate()


def _spawn(client, native="abc-defg-hij", **headers):
    return client.post("/bots", headers={"x-user-id": str(USER), **headers},
                       json={"platform": "google_meet", "native_meeting_id": native})


# ── 1. POST /bots announces requested, to the named target only ────────────────────────────────


def test_post_bots_sends_requested_to_the_named_target_within_two_seconds():
    target = _Target()
    repo = InMemoryMeetingRepo()
    app = create_app(meeting_repo=repo, runtime=FakeRuntimeClient(), token_secret=SECRET,
                     system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        began = time.monotonic()
        response = _spawn(client)
        assert response.status_code == 201, response.text
        assert _wait(lambda: target.to(BRAIN_URL))
        arrived = target.to(BRAIN_URL)[0]["at"] - began
    assert arrived < 2.0, arrived
    [sent] = target.to(BRAIN_URL)
    assert verify_signature(sent["body"], sent["headers"], BRAIN_SECRET)
    body = json.loads(sent["body"])
    assert body["event_type"] == "meeting.status_change"
    assert set(body) == {"event_id", "event_type", "api_version", "created_at", "data"}
    assert set(body["data"]) == {"meeting"}
    meeting = body["data"]["meeting"]
    for key in ENVELOPE_MEETING:
        assert meeting[key] is not None, key
    assert meeting["id"] == response.json()["id"]
    assert meeting["user_id"] == USER
    assert meeting["platform"] == "google_meet"
    assert meeting["native_meeting_id"] == "abc-defg-hij"
    assert meeting["status"] == "requested"
    assert meeting["created_at"] == response.json()["created_at"]
    # stamped with the row's creation, so it is never newer than the bot's own joining
    assert body["created_at"] == response.json()["created_at"]
    assert body["event_id"].startswith("evt_") and len(body["event_id"]) == 36
    # the web app's legacy target is terminal-only, as before
    assert target.to(WEBAPP_URL) == []


def test_the_201_never_waits_for_a_hanging_named_target():
    target = _Target(delay=1.0)
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(),
                     token_secret=SECRET, system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        began = time.monotonic()
        response = _spawn(client)
        took = time.monotonic() - began
        assert response.status_code == 201, response.text
        assert took < 0.5, took
        assert target.to(BRAIN_URL) == []            # still hanging when the caller has its 201
        assert _wait(lambda: target.to(BRAIN_URL))   # … and delivered once it answers
    assert len(target.to(BRAIN_URL)) == 1


@pytest.mark.parametrize("fault", [503, RuntimeError("target down"), asyncio.TimeoutError()],
                         ids=["503", "raises", "times-out"])
def test_a_failing_named_target_never_fails_the_spawn(fault):
    target = _Target(code=fault)
    runtime = FakeRuntimeClient()
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=runtime, token_secret=SECRET,
                     system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        response = _spawn(client)
        assert response.status_code == 201, response.text
        assert response.json()["status"] == "requested"
        assert _wait(lambda: target.to(BRAIN_URL))
    assert len(runtime.specs) == 1


def test_a_legacy_only_deployment_makes_no_call_on_post_bots():
    target = _Target()
    legacy = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=target,
                               allow_private_http=True)
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(),
                     token_secret=SECRET, system_webhook_sink=legacy)
    with TestClient(app) as client:
        assert _spawn(client).status_code == 201
        time.sleep(0.2)
    assert target.received == []


@pytest.mark.parametrize("runtime_kw", [{"fail": True}, {"dead_on_arrival": True}], ids=["spawn-fails", "dead-on-arrival"])
def test_a_failed_spawn_sends_failed_not_requested(runtime_kw):
    """fail_meeting's paths (no FSM) tell the named target the row failed; no requested for a refused spawn."""
    target = _Target()
    app = create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient(**runtime_kw),
                     token_secret=SECRET, system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        assert _spawn(client).status_code >= 400
        time.sleep(0.3)
    events = target.events(BRAIN_URL)
    if not events:                      # this runtime fault fails before any row exists: nothing to tell
        return
    assert [(e["event_type"], e["data"]["meeting"]["status"]) for e in events] == [
        ("meeting.status_change", "failed")]
    meeting = events[0]["data"]["meeting"]
    for key in ENVELOPE_MEETING:
        assert meeting[key] is not None, key
    assert target.to(WEBAPP_URL) == []


def test_fail_meeting_sends_failed_once_and_not_twice():
    from vexa_meeting_api.bots.lifecycle.system_status import announce_failures

    target = _Target()
    raw = InMemoryMeetingRepo()
    repo = announce_failures(raw, _fanout(target))

    async def run():
        m = await raw.create_meeting(user_id=USER, platform="google_meet", native_meeting_id="fm-1", data={})
        await repo.fail_meeting(meeting_id=m["id"], reason="test", failure_stage="requested")
        await repo.fail_meeting(meeting_id=m["id"], reason="again", failure_stage="requested")
        await asyncio.sleep(0.2)
        return m

    m = asyncio.run(run())
    events = target.events(BRAIN_URL)
    assert [e["data"]["meeting"]["status"] for e in events] == ["failed"]
    assert events[0]["data"]["meeting"]["id"] == m["id"]
    assert events[0]["data"]["meeting"]["failure_stage"] == "requested"


def test_a_stop_then_the_bots_terminal_have_distinct_event_ids():
    target = _Target()
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = create_app(meeting_repo=repo, runtime=runtime, token_secret=SECRET,
                     system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        response = _spawn(client, native="stop-term-1")
        meeting_id = response.json()["id"]
        conn = asyncio.run(repo.list_sessions(meeting_id=meeting_id))[-1]
        invocation = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
        auth = {"Authorization": f"Bearer {invocation['token']}"}
        for status in ("joining", "active"):
            client.post("/bots/internal/callback/lifecycle", json={"connection_id": conn, "status": status}, headers=auth)
        assert _wait(lambda: len(target.to(BRAIN_URL)) == 4)
        assert client.delete("/bots/google_meet/stop-term-1", headers={"x-user-id": str(USER)}).status_code < 300
        assert _wait(lambda: any(e["data"]["meeting"]["status"] == "stopping" for e in target.events(BRAIN_URL)))
        assert client.post("/bots/internal/callback/lifecycle", json={
            "connection_id": conn, "status": "completed", "completion_reason": "stopped", "exit_code": 0},
            headers=auth).status_code == 200
        assert _wait(lambda: any(e["data"]["meeting"]["status"] == "completed"
                                 and e["event_type"] == "meeting.status_change" for e in target.events(BRAIN_URL)))
    sc = [e for e in target.events(BRAIN_URL) if e["event_type"] == "meeting.status_change"]
    assert [e["data"]["meeting"]["status"] for e in sc] == ["requested", "joining", "active", "stopping", "completed"]
    assert len({e["event_id"] for e in target.events(BRAIN_URL)}) == len(target.events(BRAIN_URL))


def test_drain_waits_for_an_in_flight_send_and_is_bounded():
    from vexa_meeting_api.events.webhooks import drain_system_sends, track_send

    async def run():
        done = []
        async def slow(d):
            await asyncio.sleep(d); done.append(d)
        track_send(asyncio.ensure_future(slow(0.1)))
        assert await drain_system_sends(2.0) == 0 and done == [0.1]
        track_send(asyncio.ensure_future(slow(5)))
        began = time.monotonic()
        left = await drain_system_sends(0.2)
        return left, time.monotonic() - began

    left, took = asyncio.run(run())
    assert left == 1 and took < 1.0


# ── 2. the whole run: requested → joining → awaiting_admission → started → completed ──────────


def test_a_full_run_reaches_the_named_target_from_requested_on():
    target = _Target()
    customer = []

    async def customer_transport(url, body, headers):
        customer.append(json.loads(body))
        return FakeResponse(200)

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = create_app(
        meeting_repo=repo, runtime=runtime, token_secret=SECRET,
        webhook_sink=WebhookSink(customer_transport, resolver=lambda _h: ["93.184.216.34"]),
        system_webhook_sink=_fanout(target),
    )
    with TestClient(app) as client:
        response = _spawn(
            client, native="full-run-1",
            **{"x-user-webhook-url": CUSTOMER_URL, "x-user-webhook-secret": "whsec",
               "x-user-webhook-events": json.dumps({
                   "meeting.status_change": True, "meeting.started": True,
                   "meeting.completed": True})},
        )
        assert response.status_code == 201, response.text
        meeting_id = response.json()["id"]
        conn = asyncio.run(repo.list_sessions(meeting_id=meeting_id))[-1]
        invocation = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
        bot_auth = {"Authorization": f"Bearer {invocation['token']}"}
        assert _wait(lambda: len(target.to(BRAIN_URL)) == 1)
        for status in ("joining", "awaiting_admission", "active", "completed"):
            event = {"connection_id": conn, "status": status}
            if status == "completed":
                event.update(exit_code=0, completion_reason="stopped")
            assert client.post("/bots/internal/callback/lifecycle", json=event,
                               headers=bot_auth).status_code == 200
            # one at a time, so the order on the wire is the order of the run
            expected = {"joining": 2, "awaiting_admission": 3, "active": 5, "completed": 7}[status]
            assert _wait(lambda: len(target.to(BRAIN_URL)) == expected), status

    every = target.events(BRAIN_URL)
    # every status as a status_change, in order of the run ...
    assert [e["data"]["meeting"]["status"] for e in every if e["event_type"] == "meeting.status_change"] == [
        "requested", "joining", "awaiting_admission", "active", "completed"]
    # ... and the typed events as before
    assert [(e["event_type"], e["data"]["meeting"]["status"]) for e in every
            if e["event_type"] != "meeting.status_change"] == [
        ("meeting.started", "active"), ("meeting.completed", "completed")]
    brain = [e for e in every if e["event_type"] == "meeting.status_change"][:3] + [
        e for e in every if e["event_type"] != "meeting.status_change"]
    for event in brain:
        meeting = event["data"]["meeting"]
        for key in ENVELOPE_MEETING:
            assert meeting[key] is not None, (event["event_type"], key)
        assert meeting["id"] == meeting_id and meeting["user_id"] == USER
        assert set(event["data"]) == {"meeting"}
    assert len({e["event_id"] for e in brain}) == 5
    # envelope times never step back: requested (the row's creation) is the oldest of the run
    from datetime import datetime

    def _t(s):
        return datetime.fromisoformat(s.replace("Z", "+00:00"))

    stamps = [_t(e["created_at"]) for e in brain]
    assert stamps == sorted(stamps)
    # every meeting block names the same row, created once
    assert len({e["data"]["meeting"]["created_at"] for e in brain}) == 1
    # the legacy target: the terminal fact only
    assert [e["event_type"] for e in target.events(WEBAPP_URL)] == ["meeting.completed"]
    # the customer: exactly what the lifecycle sent before (no requested, no new keys)
    assert [(e["event_type"], e["data"]["meeting"].get("status")) for e in customer] == [
        ("meeting.status_change", "joining"),
        ("meeting.status_change", "awaiting_admission"),
        ("meeting.status_change", "active"),
        ("meeting.started", "active"),
        ("meeting.status_change", "completed"),
        ("meeting.completed", "completed"),
    ]
    # the customer's status_change keeps the FSM-record block it always had (no row id on it);
    # the system target's joining is a separate envelope with the same event_id
    [customer_joining] = [e for e in customer if e["event_type"] == "meeting.status_change"
                          and e["data"]["status_change"]["new_status"] == "joining"]
    assert "id" not in customer_joining["data"]["meeting"]
    assert customer_joining["event_id"] == brain[1]["event_id"]


# ── 3. which status_change a target takes ──────────────────────────────────────────────────────


def _status_change(status):
    return build_envelope("meeting.status_change", {
        "meeting": {"id": 5, "user_id": USER, "platform": "google_meet",
                    "native_meeting_id": "x", "status": status,
                    "created_at": "2026-11-29T22:02:21Z"},
        "status_change": {"old_status": None, "new_status": status, "reason": None,
                          "transition_source": "bot_callback"},
    })


@pytest.mark.parametrize("status", sorted(STATUS_CHANGE_STATUSES))
def test_a_named_target_takes_the_pre_active_statuses_and_the_legacy_target_none(status):
    t = _Target()
    legacy = SystemWebhookSink(url=WEBAPP_URL, secret=WEBAPP_SECRET, transport=t,
                               allow_private_http=True)
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=t)
    assert brain.takes(_status_change(status))
    assert not legacy.takes(_status_change(status))
    assert (asyncio.run(legacy.deliver(_status_change(status)))).status == "suppressed"
    assert (asyncio.run(brain.deliver(_status_change(status)))).status == "delivered"


@pytest.mark.parametrize("status", [None, "", "REQUESTED", "stopped", "idle", "scheduled"])
def test_every_other_status_change_is_suppressed_for_every_target(status):
    t = _Target()
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=t)
    assert not brain.takes(_status_change(status))
    assert asyncio.run(brain.deliver(_status_change(status))).status == "suppressed"
    assert t.received == []


def test_the_pre_active_body_is_the_allow_listed_projection_and_keeps_its_event_id():
    envelope = _status_change("joining")
    envelope["data"]["meeting"]["data"] = {"bot_logs": ["SECRET-LOG"], "webhook_secret": "s"}
    projected = minimal_terminal_envelope(envelope)
    assert projected["event_id"] == envelope["event_id"]
    assert projected["event_type"] == "meeting.status_change"
    assert set(projected["data"]) == {"meeting"}
    assert "SECRET-LOG" not in json.dumps(projected)
    assert minimal_terminal_envelope(projected) == projected


@pytest.mark.asyncio
async def test_a_refused_requested_retries_only_from_the_named_targets_own_queue(fake_redis):
    t = _Target(code=503)
    brain = SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=t,
                              redis=fake_redis)
    envelope = _status_change("requested")
    result = await brain.deliver(envelope)
    assert result.status in {"queued", "failed"}
    retry_key, _, _ = system_queue_keys("brain")
    [raw] = await fake_redis.lrange(retry_key, 0, -1)
    assert json.loads(raw)["payload"] == minimal_terminal_envelope(envelope)


def test_requested_event_id_is_stable_per_session_and_distinct_from_joining():
    from vexa_meeting_api.bots.lifecycle.status_webhook import build_requested_envelope, derive_event_id

    meeting = {"id": 5, "user_id": USER, "platform": "google_meet", "native_meeting_id": "x",
               "status": "requested", "created_at": "2026-11-29T22:02:21Z"}
    a = build_requested_envelope(meeting, connection_id="sess-1")
    b = build_requested_envelope(meeting, connection_id="sess-1")
    c = build_requested_envelope(meeting, connection_id="sess-2")
    assert a["event_id"] == b["event_id"] != c["event_id"]
    assert a["event_id"] != derive_event_id("sess-1", "meeting.status_change", "joining")
    assert a["data"]["status_change"] == {"old_status": None, "new_status": "requested",
                                          "reason": None, "transition_source": "creation"}


def test_a_user_stop_of_a_live_bot_sends_stopping():
    target = _Target()
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = create_app(meeting_repo=repo, runtime=runtime, token_secret=SECRET,
                     system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        response = _spawn(client, native="stop-run-1")
        assert response.status_code == 201, response.text
        meeting_id = response.json()["id"]
        conn = asyncio.run(repo.list_sessions(meeting_id=meeting_id))[-1]
        invocation = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
        bot_auth = {"Authorization": f"Bearer {invocation['token']}"}
        for status in ("joining", "active"):
            assert client.post("/bots/internal/callback/lifecycle",
                               json={"connection_id": conn, "status": status},
                               headers=bot_auth).status_code == 200
        assert _wait(lambda: len(target.to(BRAIN_URL)) == 4)
        stop = client.delete("/bots/google_meet/stop-run-1", headers={"x-user-id": str(USER)})
        assert stop.status_code < 300, stop.text
        assert _wait(lambda: any(e["data"]["meeting"]["status"] == "stopping"
                                 for e in target.events(BRAIN_URL)))
    [stopping] = [e for e in target.events(BRAIN_URL) if e["data"]["meeting"]["status"] == "stopping"]
    assert stopping["event_type"] == "meeting.status_change"
    meeting = stopping["data"]["meeting"]
    for key in ENVELOPE_MEETING:
        assert meeting[key] is not None, key
    assert meeting["id"] == meeting_id and meeting["user_id"] == USER
    assert set(stopping["data"]) == {"meeting"}
    assert target.to(WEBAPP_URL) == []
