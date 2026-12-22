"""screen.py: fastapi-guard on /hooks/ (the door the edge forwards from the internet), off unless VEXA_CONNECTIONS_SCREEN
names the policy file.

On, a sender's ordinary post is answered exactly as without it, an attack pattern in a hook's path, query or headers is
refused before the route reads the body, every other route is not screened, nothing is called outside the process, and a
refusal is logged as one typed line that carries no value.
"""
import json
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from credential_broker import screen
from credential_broker.app import create_app

POLICY = str(Path(__file__).resolve().parents[1] / "guard.v1.json")
VOLATILE = {"date", "content-length", "x-trace-id"}   # x-trace-id: new per request
PEER = ("10.1.2.3", 40000)   # a pod address, as the edge connects (the test client's default "testclient" is no ip)
HOOK = "/hooks/hk_" + "0" * 32
ATTACKS = ["?next=../../../../etc/passwd", "?q=<script>alert(1)</script>", "?id=1%27%20OR%201=1--"]


@pytest.fixture
def pair(broker):
    plain = create_app(broker, routes="brain")
    screened = create_app(broker, routes="brain")
    assert screen.mount(screened, {screen.ENV: POLICY})
    return TestClient(plain, client=PEER), TestClient(screened, client=PEER)


def test_off_mounts_nothing(broker):
    app = create_app(broker, routes="brain")
    before = list(app.user_middleware)
    assert screen.mount(app, {}) is False and screen.mount(app, {screen.ENV: "  "}) is False
    assert app.user_middleware == before


@pytest.mark.parametrize("body", ["[]", "null", '"x"', "1", '{"no_such_field": 1}', '{"rate_limit": "many"}', "{"])
def test_a_policy_that_is_not_fastapi_guards_config_is_refused(broker, tmp_path, body):
    p = tmp_path / "policy.json"
    p.write_text(body)
    with pytest.raises(ValueError):
        screen.mount(create_app(broker, routes="brain"), {screen.ENV: str(p)})


@pytest.mark.parametrize("method,path,kw", [
    ("GET", "/health", {}),
    ("GET", "/api/connections", {}),
    ("POST", HOOK, {"content": b'{"id":"evt_1","type":"invoice.paid","data":{"url":"https://example.test/a?b=c"}}',
                    "headers": {"Content-Type": "application/json", "stripe-signature": "t=1,v1=ab"}}),
    ("POST", HOOK, {"content": b"payload=%7B%22a%22%3A1%7D", "headers": {"Content-Type": "application/x-www-form-urlencoded",
                                                                       "X-Hub-Signature-256": "sha256=" + "a" * 64}}),
    ("POST", HOOK, {"content": b"", "headers": {"X-Goog-Channel-Token": "tok", "X-Goog-Resource-URI": "https://www.googleapis.com/calendar/v3/calendars/primary/events?alt=json"}}),
    ("GET", "/nowhere", {}),
])
def test_on_answers_ordinary_traffic_as_before(pair, method, path, kw):
    plain, screened = pair
    a, b = plain.request(method, path, **kw), screened.request(method, path, **kw)
    assert (a.status_code, a.content) == (b.status_code, b.content)
    assert {k: v for k, v in a.headers.items() if k not in VOLATILE} == {k: v for k, v in b.headers.items() if k not in VOLATILE}


@pytest.mark.parametrize("attack", ATTACKS)
def test_on_refuses_an_attack_on_a_hook_and_screens_no_other_route(pair, attack):
    plain, screened = pair
    assert plain.post(HOOK + attack, content=b"{}").status_code != 400
    assert screened.post(HOOK + attack, content=b"{}").status_code == 400
    assert plain.get("/api/connections" + attack).status_code == screened.get("/api/connections" + attack).status_code == 401


def test_on_calls_nothing_outside_the_process(pair, monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("an outbound connection was attempted")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    _, screened = pair
    assert screened.get("/health").status_code == 200
    assert screened.post(HOOK, content=b"{}").status_code in (401, 404)
    assert screened.post(HOOK + ATTACKS[0], content=b"{}").status_code == 400


def test_a_refusal_is_one_typed_line_with_no_value(pair, capsys, caplog):
    _, screened = pair
    canaries = {"x-hook-token": "C-HOOKTOK", "x-goog-channel-token": "C-GOOG", "X-Twilio-Signature": "C-TWILIO",
                "Svix-Signature": "C-SVIX", "Cookie": "s=C-COOKIE", "X-Vexa-Assertion": "C-ASSERT"}
    capsys.readouterr()
    with caplog.at_level("DEBUG"):
        r = screened.post(HOOK + "?code=C-CODE&sig=C-SIG&next=../../../../etc/passwd", content=b'{"secret":"C-BODY"}',
                          headers=canaries)
    assert r.status_code == 400
    out = capsys.readouterr().out
    lines = [json.loads(l) for l in out.splitlines() if '"screen_refused"' in l]
    assert len(lines) == 1 and lines[0]["fields"] == {"check": "suspicious_activity", "status": 400, "route": "/hooks/{hook}"}
    guard_lines = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("guard"))
    for canary in [v.split("=")[-1] for v in canaries.values()] + ["C-CODE", "C-SIG", "C-BODY", "passwd"]:
        assert canary not in out and canary not in guard_lines
