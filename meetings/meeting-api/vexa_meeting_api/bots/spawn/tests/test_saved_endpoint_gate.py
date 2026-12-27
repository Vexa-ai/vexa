"""A Settings-saved STT endpoint is judged by its OWN probe before a spawn uses it, when
``VEXA_CHECK_SAVED_STT`` is on.

A loopback stub STT server answers a chosen status; the conftest stub is replaced by the real probe;
only the loopback verdict of the outbound guard is lifted (any other private address still refused).
T2: config faults refuse `POST /bots` with a typed 503 before any row; ok/400/unreachable spawn; the
verdict cache bounds (ok 900 s, fault 60 s, keyed by a hash); the env backend gets no probe traffic.
T3: neither the URL nor the token reaches the 503, logs, log_event fields or the meeting row.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn import saved_stt_probe
from vexa_meeting_api.bots.spawn import bot_context
from vexa_meeting_api.bots.spawn.steps import transcription
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_shared import outbound_url

HEADERS = {"x-user-id": "7"}
TOKEN = "saved-stt-token-never-echo-9f1c"
PREFIX = "The bot was not started: your saved transcription endpoint is not working"


def _server(state):
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            self.send_response(state["status"])
            if state.get("location"):
                self.send_header("Location", state["location"])
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture()
def stub(monkeypatch):
    monkeypatch.setenv("VEXA_CHECK_SAVED_STT", "true")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "admin-key-for-tests-0123456789abcdef")
    monkeypatch.setenv("VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE", "/run/vexa-identity/public/key.pem")
    monkeypatch.setenv("RUNTIME_API_TOKEN", "runtime-caller-token-for-tests-0123456789abcdef")
    monkeypatch.setenv("DB_PASSWORD", "db-password-for-tests-0123456789abcdef")
    state = {"status": 200, "requests": []}
    env_state = {"status": 200, "requests": []}
    srv, env_srv = _server(state), _server(env_state)
    state["url"] = f"http://127.0.0.1:{srv.server_port}/secret-path-7"
    state["env"] = env_state
    # the env backend is a live server too, so any probe traffic to it would be recorded
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", f"http://127.0.0.1:{env_srv.server_port}")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "env-token")
    real_blocked = outbound_url.is_blocked_ip
    monkeypatch.setattr("vexa_shared.outbound_url.check.is_blocked_ip",
                        lambda a: False if str(a).startswith("127.") else real_blocked(a))
    monkeypatch.setattr(saved_stt_probe, "_probe", saved_stt_probe.probe_endpoint)
    clock = {"t": 1000.0}
    monkeypatch.setattr(saved_stt_probe, "_now", lambda: clock["t"])
    state["clock"] = clock
    state["saved"] = {"url": state["url"], "token": TOKEN}

    async def _ctx(user_id):
        return {"transcription": dict(state["saved"], provider="customer")}

    monkeypatch.setattr(bot_context, "fetch_bot_context", _ctx)
    events = []
    real_log = transcription.log_event
    monkeypatch.setattr(transcription, "log_event", lambda *a, **k: (events.append((a, k)), real_log(*a, **k))[1])
    state["events"] = events
    yield state
    srv.shutdown()
    env_srv.shutdown()


def _spawn(repo=None, mid="saved-stt"):
    repo = repo or InMemoryMeetingRepo()
    c = TestClient(create_app(meeting_repo=repo, runtime=FakeRuntimeClient()))
    return c.post("/bots", headers=HEADERS, json={"platform": "google_meet", "native_meeting_id": mid}), repo


def _secrets(stub):
    return [stub["url"], "secret-path-7", TOKEN, f"127.0.0.1:{stub['url'].split(':')[2].split('/')[0]}"]


@pytest.mark.parametrize("status,kind", [(401, "unauthorized"), (403, "unauthorized"),
                                         (402, "exhausted"), (404, "invalid_endpoint")])
def test_a_rejecting_saved_endpoint_refuses_before_any_row(stub, status, kind, caplog):
    stub["status"] = status
    caplog.set_level(logging.DEBUG)
    r, repo = _spawn()
    assert r.status_code == 503, r.text
    detail = r.json()["detail"]
    assert detail.startswith(PREFIX) and f"HTTP {status}" in detail
    assert repo._meetings == {}
    assert len(stub["requests"]) == 1 and stub["requests"][0]["path"] == "/secret-path-7/v1/audio/transcriptions"
    assert stub["requests"][0]["headers"].get("Authorization") == f"Bearer {TOKEN}"
    assert b"RIFF" in stub["requests"][0]["body"]
    ev = [k for a, k in stub["events"] if a and a[0] == "bot_spawn_saved_stt_endpoint_unhealthy"]
    assert ev and ev[0]["fields"] == {"kind": kind, "status": status}
    blob = r.text + caplog.text + json.dumps([k for _, k in stub["events"]], default=str)
    for s in _secrets(stub):
        assert s not in blob, f"leaked {s!r}"
    assert stub["env"]["requests"] == [], "the env backend must receive no probe traffic"


@pytest.mark.parametrize("status", [200, 400, 500, 503])
def test_a_working_saved_endpoint_spawns_and_nothing_leaks(stub, status, caplog):
    # 400: a model-validating vendor refusing whisper-1 is still ok; 5xx: down now, which refuses no bot
    stub["status"] = status
    caplog.set_level(logging.DEBUG)
    r, repo = _spawn()
    assert r.status_code == 201, r.text
    rows = json.dumps(list(repo._meetings.values()), default=str)
    blob = rows + r.text + caplog.text + json.dumps([k for _, k in stub["events"]], default=str)
    for s in _secrets(stub):
        assert s not in blob, f"leaked {s!r}"
    assert stub["env"]["requests"] == []


def test_unreachable_never_refuses(stub):
    stub["saved"] = {"url": "http://127.0.0.1:1/v1", "token": TOKEN}
    r, _ = _spawn()
    assert r.status_code == 201, r.text


def test_an_ok_verdict_lives_900s_and_a_revoked_token_refuses_after(stub):
    assert _spawn(mid="a")[0].status_code == 201
    stub["status"] = 401  # revoked at the provider
    stub["clock"]["t"] += 899
    assert _spawn(mid="b")[0].status_code == 201
    assert len(stub["requests"]) == 1, "one probe per (url, token) per TTL"
    stub["clock"]["t"] += 2
    r, repo = _spawn(mid="c")
    assert r.status_code == 503 and r.json()["detail"].startswith(PREFIX)
    assert repo._meetings == {}
    assert len(stub["requests"]) == 2


def test_a_fault_verdict_lives_60s(stub):
    stub["status"] = 401
    assert _spawn(mid="a")[0].status_code == 503
    stub["status"] = 200  # fixed at the provider
    stub["clock"]["t"] += 59
    assert _spawn(mid="b")[0].status_code == 503
    stub["clock"]["t"] += 2
    assert _spawn(mid="c")[0].status_code == 201
    assert len(stub["requests"]) == 2


def test_the_cache_holds_verdicts_only_keyed_by_a_hash(stub):
    _spawn()
    assert saved_stt_probe._cache
    dumped = json.dumps(saved_stt_probe._cache, default=str)
    for s in _secrets(stub):
        assert s not in dumped


def test_off_by_default_no_probe_and_no_refusal(stub, monkeypatch):
    monkeypatch.delenv("VEXA_CHECK_SAVED_STT")
    stub["status"] = 401
    assert _spawn()[0].status_code == 201
    assert stub["requests"] == []


@pytest.mark.parametrize("saved, asked", [("parakeet-large", b"parakeet-large"), (None, b"whisper-1"), (" ", b"whisper-1")])
def test_the_check_names_the_saved_model(stub, saved, asked):
    stub["saved"]["model"] = saved
    assert _spawn()[0].status_code == 201
    (sent,) = stub["requests"]
    assert asked in sent["body"] and (b"whisper-1" in sent["body"]) == (asked == b"whisper-1")


def test_another_saved_model_is_asked_anew(stub):
    _spawn(mid="a")
    stub["saved"]["model"] = "parakeet-large"
    _spawn(mid="b")
    assert len(stub["requests"]) == 2


def test_a_new_token_is_a_new_pair(stub):
    assert _spawn(mid="a")[0].status_code == 201
    stub["status"] = 401
    stub["saved"] = {"url": stub["url"], "token": "another-token"}
    assert _spawn(mid="b")[0].status_code == 503


def test_a_host_resolving_to_a_private_address_is_refused_without_a_connection(stub, monkeypatch):
    monkeypatch.setattr(saved_stt_probe, "resolver", lambda host: ["10.1.2.3"])
    dialled = []
    monkeypatch.setattr(saved_stt_probe.httpx, "AsyncClient", lambda *a, **k: dialled.append(1))
    stub["saved"] = {"url": "http://stt.customer.example/v1", "token": TOKEN}
    r, repo = _spawn()
    assert r.status_code == 503 and "internal or private" in r.json()["detail"]
    assert dialled == [] and repo._meetings == {}


def test_the_whole_check_has_one_time_limit_and_the_body_is_left(monkeypatch):
    read = []

    async def body():
        read.append(1)
        yield b"x"

    async def answer(request):
        await asyncio.sleep(answers_after)
        return httpx.Response(200, content=body())

    def verdict():
        return asyncio.run(saved_stt_probe.probe_endpoint("https://stt.customer.example/v1", TOKEN))

    monkeypatch.setattr(saved_stt_probe, "resolver", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(saved_stt_probe.outbound_url, "build_pinned_transport",
                        lambda resolver=None: httpx.MockTransport(answer))
    answers_after = 0
    assert verdict() == {"ok": True, "kind": None, "status": 200} and read == []
    answers_after = 5
    monkeypatch.setattr(saved_stt_probe, "_MAX_TIMEOUT_S", 0.2)
    started = time.monotonic()
    assert verdict()["kind"] == "unreachable" and time.monotonic() - started < 2


def test_a_redirect_is_not_followed(stub):
    other = {"status": 401, "requests": []}
    srv = _server(other)
    try:
        stub["status"], stub["location"] = 302, f"http://127.0.0.1:{srv.server_port}/v1/audio/transcriptions"
        _spawn()
        assert other["requests"] == [], "the Location must never be dialled"
    finally:
        srv.shutdown()


def test_capture_only_spawn_makes_no_probe(stub):
    stub["status"] = 401
    c = TestClient(create_app(meeting_repo=InMemoryMeetingRepo(), runtime=FakeRuntimeClient()))
    r = c.post("/bots", headers=HEADERS, json={"platform": "google_meet", "native_meeting_id": "x",
                                              "transcribe_enabled": False})
    assert r.status_code == 201, r.text
    assert stub["requests"] == []
