"""A Connection the broker reads from the core, with a made-up Connection.

A call the Connection lists runs with the key kept under the Grant; a call it does not list is refused and nothing is sent; an
argument the call does not list is refused; a Connection that is not vouched is not run; a request with no `run_as` runs under
the person's Grant; one with another person's Grant is refused; the cap holds; the key is in no answer or log."""
from __future__ import annotations

import base64
import copy
import json
import os
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from credential_broker import brain_gmail as g, connections as cx, declared_call, grants as gr, routes_request as rr
from credential_broker.app import create_app

PERSON = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
AUTO = "33333333-3333-4333-8333-333333333333"
GRANT = "44444444-4444-4444-8444-444444444441"
GRANT_OTHER = "44444444-4444-4444-8444-444444444442"
BROKER_ID = "55555555-5555-4555-8555-555555555555"
COLLECTION = "66666666-6666-4666-8666-666666666666"
KEY = "person-own-key-0123456789"
PUBLIC_IP = "93.184.216.34"
GOLDEN = Path(__file__).resolve().parents[2] / "shared" / "contracts" / "broker.v1" / "golden"

FEED = {
    "kind": "Connection", "name": "example-feed", "host": "api.example.test", "auth": "person", "key_header": "X-API-Key",
    "grant_days": 365,
    "calls": {
        "items.list": {"method": "GET", "path": "/items", "args": ["limit", "status"], "money": False,
                       "cap": {"n": 3, "per": "minute"}, "keep": ["items.id", "items.status", "has_more"]},
        "item.get": {"method": "GET", "path": "/items/{item_id}", "args": ["item_id"], "money": False},
        "item.start": {"method": "POST", "path": "/rooms/{room}/start", "args": ["room", "opts.lang", "name"],
                       "fixed": {"mode": "live"}, "money": False},
        "items.live": {"method": "GET", "path": "/ws", "args": ["room"], "money": False, "stream": True,
                       "open": "{\"action\":\"subscribe\",\"rooms\":[\"{room}\"]}"},
    },
}


#: each made-up call pinned by the sha256 of its declaration, as connection_pins.v1.json pins a person's calls (call_unpinned)
FEED_CALLS = {c: cx.digest(d) for c, d in FEED["calls"].items()}
RELAY = {"items.live": "/ws", "item.get": "/items/{item_id}", "file.raw": "/files/{rec}/{file_id}/raw"}   # the made-up relay calls


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    """the made-up Connections are pinned to their made-up host, as connection_pins.v1.json pins the real ones"""
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, **{n: {"host": "api.example.test", "key_header": "X-API-Key", "relay": RELAY,
                                                       "calls": FEED_CALLS}
                                                   for n in ("example-feed", "example-bad", "example-unvouched", "example-twin")}})


class FakeCore:
    def __init__(self):
        self.grants, self.states, self.reads = {}, {}, 0

    def add(self, gid, *, person=PERSON, by=None, connection="example-feed", automation=AUTO, calls=None, days=90,
            state="active", state_by=BROKER_ID, written=None):
        at = written or datetime.now(timezone.utc) - timedelta(hours=1)
        body = {"kind": "Grant", "connection": connection, "person": person, "automation": automation,
                "expires": (at + timedelta(days=days)).isoformat()}
        if calls is not None:
            body["calls"] = calls
        self.grants[gid] = {"id": gid, "by": by or person, "at": at.isoformat(), "body": body}
        self.states[gid] = [{"by": state_by, "body": {"kind": "grant", "state": state, "at": at.isoformat()}}] if state else []

    def fetch(self, gid):
        self.reads += 1
        return self.grants.get(gid), list(self.states.get(gid, []))


class Conns:
    """connections.Connections as the doors use it: get and names."""

    def __init__(self, *bodies):
        self.by = {b["name"]: b for b in bodies}

    def get(self, name):
        return self.by.get(name)

    def names(self):
        return sorted(self.by)

    def refresh(self):
        return self.names()


class Upstream:
    """The made-up service: records every request and answers from a table."""

    def __init__(self):
        self.requests, self.answers = [], {}

    def handler(self, request: httpx.Request):
        self.requests.append(request)
        path = request.url.path
        status, body = self.answers.get(path, (200, {"items": [{"id": 1, "status": "done", "secret": "x"}], "has_more": False,
                                                     "dropped": True}))
        return httpx.Response(status, json=body)


@pytest.fixture
def world(broker, store, monkeypatch):
    up = Upstream()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(up.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [PUBLIC_IP])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    key = Ed25519PrivateKey.generate()
    core = FakeCore()
    core.add(GRANT)
    core.add(GRANT_OTHER, person=OTHER)
    kept = rr.KeptAnswers(broker)
    door = rr.Door(broker, core_public_key=key.public_key(), boxes={}, broker_id=BROKER_ID, grants=core, kept=kept,
                   cap=g.DraftCap())
    door.connections = Conns(copy.deepcopy(FEED))
    door.keys = gr.KeptKeys(broker, grants=core, kept=kept)
    door.keys.keep(GRANT, "example-feed", KEY)
    door.keys.keep(GRANT_OTHER, "example-feed", "other-key")
    client = TestClient(create_app(broker, routes="brain", door=door))

    def send(call="items.list", args=None, grant=GRANT, person=PERSON, run_as=None, cause=True, connection="example-feed",
             rid=None, **extra):
        req = {"v": 1, "request_id": rid or str(uuid.uuid4()), "connection": connection, "call": call,
               "args": {"limit": 5} if args is None else args, "as": person, "grant": grant,
               "sent_at": datetime.now(timezone.utc).isoformat(), **extra}
        if run_as is not None:
            req["run_as"] = run_as
            if cause:
                req["cause"] = {"automation": run_as, "rev": 1, "item": str(uuid.uuid4()), "depth": 1}
        body = json.dumps(req, separators=(",", ":"), sort_keys=True).encode()
        sig = base64.urlsafe_b64encode(key.sign(body)).rstrip(b"=").decode()
        return client.post("/request", content=body, headers={"Brain-Signature": "ed25519=" + sig,
                                                              "Content-Type": "application/json"})
    send.door, send.key, send.client = door, key, client
    return send, core, up


def test_a_listed_call_runs_with_the_key_kept_under_the_grant_and_keeps_only_named_fields(world):
    send, core, up = world
    r = send()
    assert r.status_code == 200 and r.json()["status"] == "ok", r.text
    assert r.json()["answer"] == {"items": [{"id": 1, "status": "done"}], "has_more": False}
    req = up.requests[-1]
    assert req.headers["X-API-Key"] == KEY and "authorization" not in req.headers
    assert req.headers["host"] == "api.example.test" and req.url.host == PUBLIC_IP
    assert req.url.path == "/items" and dict(req.url.params) == {"limit": "5"}


def test_a_door_request_with_no_run_as_runs_under_the_persons_grant(world):
    send, core, up = world
    assert send().json()["status"] == "ok"
    assert send(run_as=AUTO).json()["status"] == "ok"          # the Grant's automation, with its own run_as
    a = send(run_as=OTHER).json()
    assert a["status"] == "refused" and a["reason"] == "grant_run_as"


def test_run_as_without_cause_is_not_a_broker_v1_request(world):
    send, core, up = world
    assert send(run_as=AUTO, cause=False).status_code == 400
    assert send(person=None, grant=GRANT).status_code == 400    # as null and no run_as: no automation only for a person


def test_a_call_the_connection_does_not_list_is_refused_and_nothing_is_sent(world):
    send, core, up = world
    a = send(call="items.delete", args={}).json()
    assert a["status"] == "refused" and a["reason"] == "undeclared_call" and up.requests == []


def test_an_argument_the_call_does_not_list_is_refused_and_nothing_is_sent(world):
    send, core, up = world
    a = send(args={"limit": 5, "url": "https://evil.example"}).json()
    assert a["status"] == "refused" and a["reason"] == "undeclared_argument" and up.requests == []


def test_a_stream_call_is_never_made_as_a_request(world):
    send, core, up = world
    a = send(call="items.live", args={"room": "r1"}).json()
    assert a["status"] == "refused" and a["reason"] == "stream_call" and up.requests == []


def test_another_persons_grant_is_refused(world):
    send, core, up = world
    a = send(grant=GRANT_OTHER).json()                     # as = PERSON, the Grant is OTHER's
    assert a["status"] == "refused" and a["reason"] == "grant_void" and up.requests == []


def test_a_grant_on_another_connection_and_an_inactive_grant_are_refused(world):
    send, core, up = world
    gid = str(uuid.uuid4())
    core.add(gid, connection="example-other")
    assert send(grant=gid).json()["reason"] == "grant_mismatch"
    gid2 = str(uuid.uuid4())
    core.add(gid2, state=None)
    send.door.keys.keep(gid2, "example-feed", KEY)
    assert send(grant=gid2).json()["reason"] == "grant_inactive"
    gid3 = str(uuid.uuid4())
    core.add(gid3)                                          # active, but no key was ever kept
    assert send(grant=gid3).json()["reason"] == "grant_inactive" and up.requests == []


def test_path_arguments_are_filled_and_the_rest_is_a_nested_json_body_with_fixed_values(world):
    send, core, up = world
    assert send(call="item.start", args={"room": "a b", "opts.lang": "en", "name": "x"}).json()["status"] == "ok"
    req = up.requests[-1]
    assert req.method == "POST" and req.url.raw_path == b"/rooms/a%20b/start"
    assert json.loads(req.content) == {"opts": {"lang": "en"}, "name": "x", "mode": "live"}
    a = send(call="item.get", args={"item_id": "../admin"}).json()
    assert a["status"] == "refused" and a["reason"] == "bad_argument"


def test_the_cap_holds(world):
    send, core, up = world
    got = [send().json()["status"] for _ in range(4)]
    assert got == ["ok", "ok", "ok", "failed"]
    assert len(up.requests) == 3


def test_a_private_address_is_refused(world, monkeypatch):
    send, core, up = world
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: ["10.0.0.7"])
    a = send().json()
    assert a["status"] == "refused" and a["reason"] == "private_address" and up.requests == []


def test_statuses_become_ok_refused_or_failed(world):
    send, core, up = world
    up.answers["/items"] = (404, {})
    assert send().json()["reason"] == "not_found"
    up.answers["/items"] = (503, {})
    assert send(call="item.get", args={"item_id": "1"}).json()["status"] == "ok"
    up.answers["/items/1"] = (503, {})
    assert send(call="item.get", args={"item_id": "1"}).json()["status"] == "failed"


def test_the_key_is_in_no_answer_and_no_log_line(world, caplog, capsys):
    send, core, up = world
    caplog.set_level(logging.DEBUG)
    up.answers["/items"] = (403, {"error": "denied"})
    texts = [send().text, send(call="items.delete", args={}).text, send(grant=GRANT_OTHER).text]
    assert all(KEY not in t for t in texts)
    out = capsys.readouterr().out + caplog.text
    assert "request_answered" in out and KEY not in out and "other-key" not in out


# ---- connections.py: what the broker runs ---------------------------------------------------------------------------------
def _core_transport(nodes):
    def handler(request: httpx.Request):
        if request.url.path == "/v1/walk":
            return httpx.Response(200, json={"results": [{"id": n, "depth": 1} for n in nodes]})
        nid = request.url.path.rsplit("/", 1)[-1]
        body, vouched = nodes[nid]
        return httpx.Response(200, json={"id": nid, "body": json.dumps(body), "vouched": vouched})
    return httpx.MockTransport(handler)


def test_only_vouched_connections_that_fit_broker_v1_run(tmp_path, capsys):
    token = tmp_path / "core.token"
    token.write_text("t")
    bad = copy.deepcopy(FEED); bad["name"] = "example-bad"; del bad["calls"]["items.live"]["open"]
    unvouched = copy.deepcopy(FEED); unvouched["name"] = "example-unvouched"
    twin_a = copy.deepcopy(FEED); twin_a["name"] = "example-twin"
    twin_b = copy.deepcopy(twin_a)
    grant = {"kind": "Grant", "connection": "example-feed"}
    nodes = {str(uuid.uuid4()): v for v in ((FEED, True), (bad, True), (unvouched, False), (twin_a, True), (twin_b, True),
                                             (grant, True))}
    c = cx.Connections("http://core:8000", str(token), COLLECTION, transport=_core_transport(nodes))
    assert c.refresh() == ["example-feed"]
    assert c.get("example-feed")["host"] == "api.example.test" and c.get("example-unvouched") is None
    assert capsys.readouterr().out.count("connection_not_run") == 3


def test_a_core_that_does_not_answer_keeps_the_last_read(tmp_path):
    token = tmp_path / "core.token"
    token.write_text("t")
    ok = {str(uuid.uuid4()): (FEED, True)}
    c = cx.Connections("http://core:8000", str(token), COLLECTION, transport=_core_transport(ok))
    c.refresh()
    c._transport = httpx.MockTransport(lambda r: httpx.Response(503))
    assert c.refresh() == ["example-feed"] and c.get("example-feed") is not None


def test_the_collection_setting_is_a_uuid():
    with pytest.raises(ValueError):
        cx.Connections("http://core:8000", "/nonexistent", "not-a-uuid")


@pytest.mark.parametrize("name", sorted(p.name for p in GOLDEN.glob("*.json")
                                        if json.loads(p.read_text()).get("schema", "").endswith("$defs/connection")))
def test_fits_agrees_with_every_connection_golden_of_broker_v1(name):
    d = json.loads((GOLDEN / name).read_text())
    assert (cx.fits(d["value"]) == "") == (d["verdict"] == "accept"), cx.fits(d["value"])


def test_the_seed_connections_fit_broker_v1():
    root = Path(os.environ.get("PKG_SEED") or Path(__file__).resolve().parents[3] / "app" / "stand-seed")   # pkg.corepath's seed
    for p in (root / "meetings" / "vexa-meetings.connection", root / "connectors" / "google-calendar.connection"):
        body = json.loads(p.read_text())
        assert cx.fits(body) == "" and cx.pinned(body) == "", (p.name, cx.fits(body), cx.pinned(body))
        assert all(cx.call_pinned(body, c) == "" for c in body["calls"]), p.name
