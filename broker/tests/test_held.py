"""held-connections.v1 (held/door.py).

The three verbs over the wire: a body signed by a caller's own key, 60 s, seen once. A secret is read or written, and a state set,
only when the kind's hand-out pin names the caller AND the owner's Grant names the Connection, the caller's automation and
hand_out. list never answers a secret. The pin file parses with the new line and the old pins unchanged."""
from __future__ import annotations

import base64
import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from vexa_broker.connections import catalog as cx
from vexa_broker.held import door as rh
from vexa_broker.app import create_app
from conftest import PQ_KEY, PQ_NEXT, PQ_OTHER, pq_header, pq_pem

OWNER = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
AUTO = "33333333-3333-4333-8333-333333333333"
AUTO2 = "33333333-3333-4333-8333-333333333334"
CONN = "44444444-4444-4444-8444-444444444441"
CONN2 = "44444444-4444-4444-8444-444444444442"
GRANT = "55555555-5555-4555-8555-555555555551"
GRANT2 = "55555555-5555-4555-8555-555555555552"
PINS = {"cal": {"host": "api.example.com", "key_header": None},
        "held-kind": {"host": None, "key_header": None, "hand_out_to": ["host-a"]},
        "held-other": {"host": None, "key_header": None, "hand_out_to": ["host-b"]},
        "held-tix": {"host": None, "key_header": None, "ticket_by": ["host-a"], "ticket_for": ["bot-runtime"]}}
ME, YOU = "user:7", "user:12"
CONTRACT = Path(__file__).resolve().parents[1] / "contracts" / "held-connections.v1"
SCHEMA = json.loads((CONTRACT / "held-connections.schema.json").read_text())
ROUTES = {r["path"]: r for r in SCHEMA["x-routes"]}
SECRET = {"cookies": [{"name": "sid", "value": "secret-value-0123456789"}], "origin": "https://example.test"}


def _pem(key) -> str:
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def fits(names, value) -> bool:
    return any(Draft202012Validator({"$ref": "#/$defs/" + n, "$defs": SCHEMA["$defs"]}).is_valid(value) for n in names)


class ContractClient(TestClient):
    """A client that holds every held call to held-connections.v1: the answer is one its route states for that status, and a body
    the broker took past its shape is one the route's request shapes allow."""

    def post(self, url, *, content, **kw):
        r, route = super().post(url, content=content, **kw), ROUTES[str(url)]
        assert fits(route["answers"][str(r.status_code)], r.json()), (url, r.status_code)
        if r.status_code in (200, 409):
            assert fits(route["requests"], json.loads(content)), url
        return r


class Grants:
    def __init__(self):
        self.nodes: dict = {}

    def put(self, gid, *, person=OWNER, by=None, connection=CONN, automation=AUTO, calls=("hand_out",), days=30, at=None,
            states=(), whom=(ME,)):
        at = at or datetime.now(timezone.utc) - timedelta(minutes=1)
        body = {"kind": "Grant", "connection": connection, "person": person, "automation": automation,
                "expires": (at + timedelta(days=days)).isoformat(), "calls": list(calls)}
        if whom is not None:
            body["for"] = list(whom)
        self.nodes[gid] = ({"id": gid, "by": by or person, "at": at.isoformat(), "body": body},
                           [{"by": "x", "body": {"kind": "grant", "state": s}} for s in states])

    def fetch(self, gid):
        return self.nodes.get(gid, (None, []))


class Writer:
    def __init__(self):
        self.facts = []

    def add_fact(self, node, body, source, **kw):
        self.facts.append((node, body, source))


class Held(tuple):
    door = None
    client = None


@pytest.fixture
def held(broker, monkeypatch):  # noqa: C901
    ka, kb = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    callers = {"host-a": {"key": load_pem_public_key(_pem(ka).encode()), "automation": AUTO},
               "host-b": {"key": load_pem_public_key(_pem(kb).encode()), "automation": AUTO2}}
    grants, writer = Grants(), Writer()
    door = rh.HeldDoor(broker, callers=callers, grants=grants, writer=writer, pins=PINS)

    monkeypatch.setattr(rh, "unconfigured", lambda: rh.build(door))      # the held door alone, with no request door
    client = ContractClient(create_app(broker, routes="brain", door=None))
    signers = {"host-a": ka, "host-b": kb}

    def call(verb, caller="host-a", key=None, raw=None, pq=None, **fields):
        path = rh.PATHS["secret" if verb in ("read", "write") else verb]
        body = {"v": 1, "call_id": str(uuid.uuid4()), "caller": caller,
                "sent_at": datetime.now(timezone.utc).isoformat(), **({"op": verb} if verb in ("read", "write") else {}),
                "requester": ME, **fields}
        raw = raw if raw is not None else json.dumps(body, separators=(",", ":")).encode()
        sig = base64.urlsafe_b64encode((key or signers[caller]).sign(raw)).rstrip(b"=").decode()
        return client.post(path, content=raw, headers={"Brain-Signature": "ed25519=" + sig,
                                                        "Content-Type": "application/json",
                                                        **({"Brain-Signature-PQ": pq(raw)} if pq else {})})

    def make(cid=CONN, gid=GRANT, kind="held-kind", **g):
        grants.put(gid, connection=cid, **g)
        r = call("write", connection=cid, grant=gid, if_version=0, secret=SECRET, kind=kind, provider="acme")
        return r
    out = Held((call, make, grants, writer, broker))
    out.door = door
    out.client = client
    return out


def test_the_contract_names_the_routes_and_limits_of_the_code():
    assert {r["path"]: r["max_bytes"] for r in SCHEMA["x-routes"]} == {rh.PATHS[n]: rh.MAX_BODY[n] for n in rh.PATHS}
    assert {r["path"] for r in SCHEMA["x-routes"] if not r["signed"]} == {rh.PATHS["redeem"]}


def test_every_refusal_word_of_the_code_is_in_the_contract():
    code = Path(rh.__file__).read_text()
    raised = lambda cls: set(re.findall(r'gr\.%s\("(\w+)"' % cls, code)) - {"connection_"}
    words = lambda name: set(SCHEMA["$defs"][name]["properties"]["reason"]["enum"])
    assert words("refused") == raised("Refused") | {"connection_off", "connection_refused", "grant_void"}   # grant_void: grants.py
    assert words("failed") == raised("Failed") | {"store_unavailable", "core_unavailable", "core_bad_answer", "core_refused"}   # the store, the core


@pytest.mark.parametrize("path", sorted((CONTRACT / "golden").glob("*.json")), ids=lambda p: p.stem)
def test_the_code_gives_every_request_golden_its_verdict(path):
    g = json.loads(path.read_text())
    name, value = g["schema"].rsplit("/", 1)[1], g["value"]
    if name in rh.KEYS or name == "redeem":
        assert (g["verdict"] == "accept") == (not (rh.redeem_shape(value) if name == "redeem" else rh.shape(name, value)))


def test_pin_file_parses_with_the_hand_out_line_and_old_pins_unchanged():
    pins = cx.load_pins()
    # `hook`: the sha256 of each Connection's hook block (test_declared_pins.py recomputes it); host and key header unchanged
    assert {k: v for k, v in pins["vexa-meetings"].items() if k not in ("relay", "hook", "calls", "unkept")} == {"host": "api.cloud.vexa.ai", "key_header": "X-API-Key"}
    assert {k: v for k, v in pins["google-calendar"].items() if k not in ("hook", "calls", "provider", "body")} == {"host": "www.googleapis.com", "key_header": None}
    assert pins["browser-profile"] == {"host": None, "key_header": None, "hand_out_to": ["browser-host"]}
    assert cx.hand_out_to("browser-profile") == ("browser-host",)
    assert cx.hand_out_to("vexa-meetings") == () and cx.hand_out_to("nope") == ()


@pytest.mark.parametrize("pin", [
    {"host": "api.example.com", "key_header": None, "hand_out_to": ["a"]},     # a hand-out pin has no host
    {"host": None, "key_header": "X-Key", "hand_out_to": ["a"]},
    {"host": None, "key_header": None, "hand_out_to": []},
    {"host": None, "key_header": None, "hand_out_to": ["a", "a"]},
    {"host": None, "key_header": None, "hand_out_to": ["Bad Name"]},
    {"host": None, "key_header": None, "hand_out_to": "a"},
    {"host": None, "key_header": None},                                       # a call pin needs its host
    {"host": None, "key_header": None, "hand_out_to": ["a"], "extra": 1},
])
def test_bad_pins_stop_the_boot(tmp_path, pin):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"x": pin}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)


def test_a_hand_out_pin_never_runs_a_call():
    body = {"name": "held-kind", "host": None, "key_header": None}
    assert cx.pinned(body, PINS) == "not pinned"


def test_write_read_list_state_round_trip(held):
    call, make, grants, writer, broker = held
    r = make()
    assert r.status_code == 200 and r.json() == {"connection": CONN, "version": 1}
    r = call("read", connection=CONN, grant=GRANT)
    assert r.status_code == 200 and r.json() == {"connection": CONN, "version": 1, "state": "ok", "secret": SECRET}
    assert r.headers["cache-control"] == "no-store"
    r = call("write", connection=CONN, grant=GRANT, if_version=1, secret={"v": 2})
    assert r.json() == {"connection": CONN, "version": 2}
    r = call("list", **{})
    assert r.json() == {"connections": [{"id": CONN, "kind": "held-kind", "provider": "acme", "state": "ok",
                                         "version": 2, "grant": GRANT}]}
    assert "secret" not in r.text and "secret-value" not in r.text
    r = call("state", connection=CONN, grant=GRANT, state="expired")
    assert r.json() == {"connection": CONN, "state": "expired", "version": 2}
    assert writer.facts == [(GRANT, {"kind": "held_state", "connection": CONN, "state": "expired"}, "held:/held/state")]
    assert call("list", **{}).json()["connections"][0]["state"] == "expired"
    assert call("read", connection=CONN, grant=GRANT).json()["version"] == 2     # a state never moves the secret's version


def test_if_version_is_the_stores_cas(held):
    call, make, *_ = held
    make()
    assert call("write", connection=CONN, grant=GRANT, if_version=3, secret={}).json() == \
        {"status": "refused", "reason": "version_conflict"}
    r = make()
    assert r.status_code == 409 and r.json()["reason"] == "connection_exists"


def test_a_caller_the_pin_does_not_name_gets_nothing(held):
    call, make, grants, *_ = held
    make()
    grants.put(GRANT2, automation=AUTO2)                       # even with a Grant naming host-b's automation
    r = call("read", caller="host-b", connection=CONN, grant=GRANT2)
    assert r.status_code == 409 and r.json()["reason"] == "caller_not_pinned"
    assert call("list", caller="host-b", **{}).json() == {"connections": []}


def test_a_kind_without_a_hand_out_pin_is_never_held(held):
    call, make, *_ = held
    for kind in ("cal", "not-a-pin"):
        r = make(kind=kind)
        assert r.status_code == 409 and r.json()["reason"] == "kind_not_pinned"


@pytest.mark.parametrize("change, reason", [
    ({"automation": AUTO2}, "grant_caller"),
    ({"calls": ("read",)}, "grant_call"),
    ({"connection": CONN2}, "grant_mismatch"),
    ({"by": OTHER}, "grant_void"),
    ({"days": 400}, "grant_expired"),
    ({"at": datetime.now(timezone.utc) - timedelta(days=31)}, "grant_expired"),
    ({"states": ("revoked",)}, "grant_inactive"),
    ({"states": ("expired",)}, "grant_inactive"),
])
def test_the_grant_lock(held, change, reason):
    call, make, grants, *_ = held
    make()
    grants.put(GRANT, **change)
    for verb, extra in (("read", {}), ("state", {"state": "off"}), ("write", {"if_version": 1, "secret": {}})):
        r = call(verb, connection=CONN, grant=GRANT, **extra)
        assert r.status_code == 409 and r.json() == {"status": "refused", "reason": reason}, verb
    assert call("list", **{}).json() == {"connections": []}


def test_a_missing_grant_and_another_owners_grant(held):
    call, make, grants, *_ = held
    make()
    assert call("read", connection=CONN, grant=GRANT2).json()["reason"] == "grant_missing"
    grants.put(GRANT2, person=OTHER)                           # OTHER grants a Connection that is not theirs
    assert call("read", connection=CONN, grant=GRANT2).json()["reason"] == "owner_mismatch"
    assert call("list", requester=YOU).json() == {"connections": []}


def test_unknown_connection(held):
    call, *_ = held
    assert call("read", connection=CONN, grant=GRANT).json()["reason"] == "unknown_connection"


def test_the_wire(held):
    call, make, *_ = held
    make()
    other = Ed25519PrivateKey.generate()
    assert call("read", key=other, connection=CONN, grant=GRANT).status_code == 401          # not the caller's key
    assert call("read", caller="nobody", key=other, connection=CONN, grant=GRANT).status_code == 401
    old = (datetime.now(timezone.utc) - timedelta(seconds=90)).isoformat()
    assert call("read", connection=CONN, grant=GRANT, sent_at=old).status_code == 401        # 60 s
    raw = json.dumps({"v": 1, "call_id": str(uuid.uuid4()), "caller": "host-a", "requester": ME, "op": "read", "connection": CONN,
                      "grant": GRANT, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert call("read", raw=raw).status_code == 200
    assert call("read", raw=raw).status_code == 401                                          # seen once
    assert call("read", connection=CONN, grant=GRANT, extra=1).status_code == 400             # closed objects
    assert call("state", connection=CONN, grant=GRANT, state="gone").status_code == 400
    assert call("write", connection=CONN2, grant=GRANT, if_version=0, secret={}).status_code == 400   # create needs kind+provider
    assert call("write", connection=CONN, grant=GRANT, if_version=1, secret={}, kind="held-kind",
                provider="acme").status_code == 400


def test_no_secret_in_logs(held, caplog):
    call, make, *_ = held
    with caplog.at_level(logging.DEBUG):
        make()
        call("read", connection=CONN, grant=GRANT)
        call("list", **{})
    assert "secret-value" not in caplog.text


def test_unconfigured_paths_answer_503(broker):
    client = ContractClient(create_app(broker, routes="brain", door=None))
    for p in rh.PATHS.values():
        assert client.post(p, content=b"{}").status_code == 503


def test_callers_file(tmp_path):
    k = Ed25519PrivateKey.generate()
    p = tmp_path / "callers.json"
    p.write_text(json.dumps({"contract": "held_callers.v1", "callers": {"host-a": {"key": _pem(k), "automation": AUTO}}}))
    assert rh.load_callers(p)["host-a"]["automation"] == AUTO
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    for bad in ({"host-a": {"key": priv, "automation": AUTO}}, {"host-a": {"key": _pem(k), "automation": "x"}}, {},
                {"Bad": {"key": _pem(k), "automation": AUTO}}):
        p.write_text(json.dumps({"contract": "held_callers.v1", "callers": bad}))
        with pytest.raises(ValueError):
            rh.load_callers(p)
    with pytest.raises(ValueError):
        rh.from_env(None, {"VEXA_HELD_CALLERS_FILE": str(p)})
    assert rh.from_env(None, {}) is None


def test_routes_are_owned_and_the_secret_route_is_a_classed_hand_out():
    spec = json.loads((Path(rh.__file__).parents[1] / "broker-routes.v1.json").read_text())
    by = {(r["method"], r["path"]): r for r in spec["routes"]}
    assert by[("POST", "/held/secret")]["class"] == "credential-handout" and by[("POST", "/held/secret")]["ruling"]
    assert by[("POST", "/held/list")]["class"] == "other" and by[("POST", "/held/state")]["class"] == "other"


def test_nothing_is_parsed_before_the_signature(held):
    call, *_ = held
    deep = b"[" * 200000 + b"]" * 200000                       # would raise RecursionError in a parser
    assert call("read", raw=deep).status_code == 401           # signed by host-a, still refused: not a held body
    other = Ed25519PrivateKey.generate()
    assert call("read", raw=deep, key=other).status_code == 401


def test_a_body_naming_another_caller_than_its_signer(held):
    call, make, grants, *_ = held
    make()
    grants.put(GRANT2, automation=AUTO2)
    raw = json.dumps({"v": 1, "call_id": str(uuid.uuid4()), "caller": "host-a", "requester": ME, "op": "read", "connection": CONN,
                      "grant": GRANT, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert call("read", caller="host-b", raw=raw).status_code == 401      # host-b's key, body says host-a


def test_create_checks_both_locks_before_existence(held):
    call, make, grants, *_ = held
    make()
    grants.put(GRANT2, automation=AUTO2)
    r = call("write", caller="host-b", connection=CONN, grant=GRANT2, if_version=0, secret={}, kind="held-kind", provider="x")
    assert r.json()["reason"] == "caller_not_pinned"            # never "connection_exists" to a caller the pin does not name
    grants.put(GRANT2, connection=CONN2, days=400)
    r = call("write", connection=CONN2, grant=GRANT2, if_version=0, secret={}, kind="held-kind", provider="x")
    assert r.json()["reason"] == "grant_expired"
    grants.put(GRANT2, connection=CONN2, by=OTHER)
    r = call("write", connection=CONN2, grant=GRANT2, if_version=0, secret={}, kind="held-kind", provider="x")
    assert r.json()["reason"] == "grant_void"


def test_state_with_another_owners_grant(held):
    call, make, grants, writer, _ = held
    make()
    grants.put(GRANT2, person=OTHER)
    assert call("state", connection=CONN, grant=GRANT2, state="off").json()["reason"] == "owner_mismatch"
    assert writer.facts == []


def test_a_repeat_state_writes_no_fact(held):
    call, make, grants, writer, _ = held
    make()
    for _ in range(3):
        assert call("state", connection=CONN, grant=GRANT, state="refused").status_code == 200
    assert len(writer.facts) == 1


def test_a_replayed_write_is_refused(held):
    call, make, *_ = held
    make()
    raw = json.dumps({"v": 1, "call_id": str(uuid.uuid4()), "caller": "host-a", "requester": ME, "op": "write", "connection": CONN,
                      "grant": GRANT, "if_version": 1, "secret": {"n": 2}, "sent_at": datetime.now(timezone.utc).isoformat()}).encode()
    assert call("write", raw=raw).json()["version"] == 2
    assert call("write", raw=raw).status_code == 401


def test_a_body_past_its_limit(held):
    call, *_ = held
    big = {"blob": "x" * (1024 * 1024)}
    r = call("write", connection=CONN, grant=GRANT, if_version=1, secret=big)
    assert r.status_code == 413
    assert call("list", pad="x" * 20000).status_code == 413


def test_list_follows_a_new_grant_and_the_follower_erases_an_ended_one(held):
    call, make, grants, writer, broker = held
    make()
    grants.put(GRANT2)                                           # the owner's next Grant on the same item
    assert call("read", connection=CONN, grant=GRANT2).status_code == 200
    assert call("list", **{}).json()["connections"][0]["grant"] == GRANT2
    grants.put(GRANT, states=("revoked",))                       # the old one ends: the item lives on under GRANT2
    assert held.door.tick() == 0
    grants.put(GRANT2, states=("revoked",))
    assert held.door.tick() == 1
    assert call("read", connection=CONN, grant=GRANT2).json()["reason"] == "unknown_connection"
    assert call("list", **{}).json() == {"connections": []}
    assert broker.store.get(rh.record_path(CONN)) is None and broker.store.get(rh.state_path(CONN)) is None


def test_the_follower_erases_nothing_when_the_core_does_not_answer(held):
    call, make, grants, *_ = held
    make()
    from vexa_broker.connections import grants as gr

    def down(gid):
        raise gr.Failed("core_unavailable", 30)
    grants.fetch = down
    assert held.door.tick() == 0


def test_two_callers_may_not_share_an_automation(tmp_path):
    a, b = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    p = tmp_path / "callers.json"
    p.write_text(json.dumps({"contract": "held_callers.v1", "callers": {"host-a": {"key": _pem(a), "automation": AUTO},
                                                                         "host-b": {"key": _pem(b), "automation": AUTO}}}))
    with pytest.raises(ValueError):
        rh.load_callers(p)


def test_from_env_on_a_request_door(tmp_path, broker):
    k = Ed25519PrivateKey.generate()
    p = tmp_path / "callers.json"
    p.write_text(json.dumps({"contract": "held_callers.v1", "callers": {"host-a": {"key": _pem(k), "automation": AUTO}}}))

    class Connect:
        writer = Writer()

    class Door:
        b, grants, connect = broker, Grants(), Connect()
    h = rh.from_env(Door(), {"VEXA_HELD_CALLERS_FILE": str(p)})
    assert isinstance(h, rh.HeldDoor) and h.grants is Door.grants and h.writer is Connect.writer and set(h.callers) == {"host-a"}


def test_a_pass_racing_a_create_keeps_the_item_listed(held):
    call, make, grants, writer, broker = held
    real_put = broker.store.put

    import threading
    passes = []

    def put(path, data, *, cas=None):                       # a pass starts between the index add and the record
        if path == rh.record_path(CONN) and cas == 0:
            t = threading.Thread(target=lambda: passes.append(held.door.tick()))
            t.start()
            t.join(0.3)                                      # it waits on the item: the create holds it
            passes.append(t)
        return real_put(path, data, cas=cas)
    broker.store.put = put
    assert make().status_code == 200
    broker.store.put = real_put
    passes[0].join(5)
    assert not passes[0].is_alive()
    assert [r["id"] for r in call("list", **{}).json()["connections"]] == [CONN]


def test_a_pass_racing_a_newer_grant_erases_nothing(held):
    call, make, grants, writer, broker = held
    make()
    grants.put(GRANT, states=("revoked",))
    grants.put(GRANT2)
    real = grants.fetch

    def fetch(gid):                                         # while the pass reads the old Grant, a call moves to the new one
        out = real(gid)
        if gid == GRANT:
            assert call("read", connection=CONN, grant=GRANT2).status_code == 200
        return out
    grants.fetch = fetch
    assert held.door.tick() == 0
    grants.fetch = real
    assert call("read", connection=CONN, grant=GRANT2).status_code == 200


def test_the_requester_lock(held):
    call, make, grants, writer, _ = held
    make()
    for verb, extra in (("read", {}), ("state", {"state": "off"}), ("write", {"if_version": 1, "secret": {}})):
        r = call(verb, connection=CONN, grant=GRANT, requester=YOU, **extra)
        assert r.json() == {"status": "refused", "reason": "grant_requester"}, verb
    assert call("list", requester=YOU).json() == {"connections": []}
    grants.put(GRANT, whom=None)                                  # a Grant with no `for` is opened to nobody
    assert call("read", connection=CONN, grant=GRANT).json()["reason"] == "grant_mismatch"
    grants.put(GRANT, whom=("Bad Id",))
    assert call("read", connection=CONN, grant=GRANT).json()["reason"] == "grant_mismatch"
    grants.put(GRANT2, connection=CONN2, whom=(YOU,))
    r = call("write", connection=CONN2, grant=GRANT2, if_version=0, secret={}, kind="held-kind", provider="x")
    assert r.json()["reason"] == "grant_requester"                 # a create too


def test_list_by_requester_across_owners_and_a_widened_grant(held):
    call, make, grants, writer, broker = held
    make()                                                       # OWNER's item, for ME
    grants.put(GRANT2, person=OTHER, connection=CONN2, whom=(ME, YOU))
    r = call("write", connection=CONN2, grant=GRANT2, if_version=0, secret={}, kind="held-kind", provider="x")
    assert r.status_code == 200
    assert sorted(x["id"] for x in call("list").json()["connections"]) == [CONN, CONN2]
    assert [x["id"] for x in call("list", requester=YOU).json()["connections"]] == [CONN2]
    grants.put(GRANT, whom=(ME, YOU))                            # the owner widens whom the Grant lists
    assert held.door.tick() == 0                                 # the follower carries it to list
    assert sorted(x["id"] for x in call("list", requester=YOU).json()["connections"]) == [CONN, CONN2]
    grants.put(GRANT, whom=(ME,))
    held.door.tick()
    assert [x["id"] for x in call("list", requester=YOU).json()["connections"]] == [CONN2]


def test_a_broker_v1_grant_check_still_refuses_for(held):
    from vexa_broker.connections import grants as gr
    g = {"id": GRANT, "by": OWNER, "at": "2026-12-01T00:00:00+00:00",
         "body": {"kind": "Grant", "connection": "x", "person": OWNER, "automation": AUTO, "expires": "2026-12-20T00:00:00+00:00",
                  "for": [ME]}}
    with pytest.raises(gr.Refused):
        gr.grant_body(g, gid=GRANT, person=OWNER)                # broker.v1 Grants are unchanged: `for` is a hand-out Grant's only


def test_the_follower_applies_the_365_day_cap(held):
    call, make, grants, *_ = held
    make()
    grants.put(GRANT, days=400)                                  # unusable (granted() refuses it): not kept for 400 days either
    assert held.door.tick() == 1


def test_a_write_and_a_pass_never_interleave_on_one_item(held):
    call, make, grants, writer, broker = held
    make()
    grants.put(GRANT, states=("revoked",))
    grants.put(GRANT2)
    real = grants.fetch

    def fetch(gid):                                              # the pass has read the old Grant; a write under the new one lands
        out = real(gid)
        if gid == GRANT:
            assert call("write", connection=CONN, grant=GRANT2, if_version=1, secret={"n": 2}).json()["version"] == 2
        return out
    grants.fetch = fetch
    assert held.door.tick() == 0
    grants.fetch = real
    assert call("read", connection=CONN, grant=GRANT2).json()["secret"] == {"n": 2}


# Brain-Signature-PQ on the held door: the signer's own ML-DSA key (callers file `pq_key`), same modes as the request door
HELD_PQ = {"none": None, "good": lambda raw: pq_header(raw), "next_key": lambda raw: pq_header(raw, key=PQ_NEXT),
           "other_key": lambda raw: pq_header(raw, key=PQ_OTHER),
           "wrong_context": lambda raw: pq_header(raw, context=b"brain/request/v1"),
           "other_body": lambda raw: pq_header(raw + b" ")}
HELD_PQ_OK = {"off": set(HELD_PQ), "accept": {"good", "next_key"}, "require": {"good", "next_key"}}   # host-a is enrolled: no Ed25519-only call


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
@pytest.mark.parametrize("case", list(HELD_PQ))
def test_the_pq_half_of_a_held_call(held, mode, case):
    call, make, grants, writer, broker = held
    held.door.pq_mode, held.door.callers["host-a"]["pq"] = mode, [PQ_NEXT.public_key(), PQ_KEY.public_key()]
    assert (call("list", pq=HELD_PQ[case]).status_code == 200) == (case in HELD_PQ_OK[mode])


def test_a_caller_without_a_pq_key_cannot_use_the_pq_header(held):
    call, make, grants, writer, broker = held
    held.door.pq_mode = "accept"
    assert call("list", pq=HELD_PQ["good"]).status_code == 401
    assert call("list", caller="host-b", pq=HELD_PQ["none"]).status_code == 200
    held.door.callers["host-b"]["pq"] = [PQ_KEY.public_key()]      # host-a's key does not stand in for host-b's
    held.door.callers["host-a"]["pq"] = [PQ_OTHER.public_key()]
    assert call("list", caller="host-b", pq=HELD_PQ["good"]).status_code == 200
    assert call("list", caller="host-a", pq=HELD_PQ["good"]).status_code == 401


def test_callers_file_with_pq_keys(tmp_path):
    k = Ed25519PrivateKey.generate()

    def load(**c):
        p = tmp_path / "callers.json"
        p.write_text(json.dumps({"contract": "held_callers.v1", "callers": {"host-a": {"key": _pem(k), "automation": AUTO, **c}}}))
        return rh.load_callers(p)["host-a"]["pq"]
    assert load() == [] and len(load(pq_key=pq_pem(PQ_KEY, PQ_NEXT))) == 2
    for bad in ("", "nonsense", _pem(k), 7, "-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n"):
        with pytest.raises(ValueError):
            load(pq_key=bad)


def test_from_env_require_needs_a_pq_key_for_every_caller(tmp_path, broker):
    p = tmp_path / "callers.json"
    p.write_text(json.dumps({"contract": "held_callers.v1", "callers": {
        "host-a": {"key": _pem(Ed25519PrivateKey.generate()), "automation": AUTO, "pq_key": pq_pem(PQ_KEY)},
        "host-b": {"key": _pem(Ed25519PrivateKey.generate()), "automation": AUTO2}}}))

    class Connect:
        writer = Writer()

    class Door:
        b, grants, connect, pq_mode = broker, Grants(), Connect(), "off"
    env = {"VEXA_HELD_CALLERS_FILE": str(p)}
    d = Door(); d.pq_mode = "accept"                               # the request door's mode, read once by settings.load
    assert rh.from_env(d, env).pq_mode == "accept"
    d.pq_mode = "require"
    with pytest.raises(ValueError):
        rh.from_env(d, env)


# ---- tickets (held-connections.v1 § ticket): the caller asks, the bot redeems once, nobody holds a standing key -------------

def _tix(held, *, calls=("hand_out", "ticket"), ttl=600, launch="launch:1", **kw):
    call, make, grants, writer, broker = held
    held.door.pins = dict(PINS, **{"held-tix": dict(PINS["held-tix"], hand_out_to=["host-a"])})   # host-a makes the item once
    r = make(kind="held-tix", calls=calls)
    assert r.status_code == 200
    held.door.pins = PINS                                   # then host-a may only ask tickets, never read
    return call("ticket", connection=CONN, grant=GRANT, launch=launch, redeemer="bot-runtime", ttl=ttl, **kw)


def _redeem(held, ticket, op="read", launch="launch:1", **f):
    body = {"v": 1, "ticket": ticket, "launch": launch, "op": op, **f}
    return held.client.post(rh.PATHS["redeem"], content=json.dumps(body).encode(), headers={"Content-Type": "application/json"})


def test_ticket_then_one_read_one_write_back_state_any(held):
    r = _tix(held)
    assert r.status_code == 200, r.text
    t = r.json()["ticket"]
    assert "secret" not in r.text and "secret-value" not in r.text           # the asking caller never sees the secret
    assert held[0]("read", connection=CONN, grant=GRANT).json()["reason"] == "kind_not_pinned"   # a ticket pin is no hand-out
    r = _redeem(held, t)
    assert r.status_code == 200 and r.json()["secret"] == SECRET
    assert _redeem(held, t).json() == {"status": "refused", "reason": "ticket_used"}
    r = _redeem(held, t, op="write", if_version=1, secret={"v": 2})
    assert r.status_code == 200 and r.json()["version"] == 2
    assert _redeem(held, t, op="write", if_version=2, secret={"v": 3}).json()["reason"] == "ticket_used"
    assert _redeem(held, t, op="state", state="expired").json()["state"] == "expired"
    assert _redeem(held, t, op="state", state="ok").json()["state"] == "ok"
    digests = held.door.b.store.get(rh.TICKETS).data["tickets"]
    assert len(digests) == 1 and t not in json.dumps(held.door.b.store.get(rh.ticket_path(digests[0])).data)   # only its hash kept


def test_ticket_is_bound_to_its_launch_and_unknown_tickets_refuse(held):
    t = _tix(held).json()["ticket"]
    assert _redeem(held, t, launch="launch:2").json()["reason"] == "ticket_launch"
    assert _redeem(held, "A" * 43).json()["reason"] == "ticket_unknown"
    assert _redeem(held, "short").status_code == 400


def test_a_grant_without_ticket_or_ending_it_refuses(held):
    assert _tix(held, calls=("hand_out",)).json()["reason"] == "grant_call"


def test_ending_the_grant_ends_the_ticket(held):
    t = _tix(held).json()["ticket"]
    held[2].put(GRANT, connection=CONN, calls=("hand_out", "ticket"), states=("revoked",))
    assert _redeem(held, t).json()["reason"] == "grant_inactive"


def test_ticket_pins_redeemer_and_ttl(held):
    assert _tix(held, ttl=10).status_code == 400
    call = held[0]
    assert call("ticket", connection=CONN, grant=GRANT, launch="l:1", redeemer="someone-else", ttl=600).json()["reason"] == "redeemer_not_pinned"
    assert call("ticket", caller="host-b", connection=CONN, grant=GRANT, launch="l:1", redeemer="bot-runtime", ttl=600).json()["reason"] == "caller_not_pinned"


def test_one_live_ticket_a_launch_and_a_cap_an_item(held):
    assert _tix(held).status_code == 200
    call = held[0]
    ask = lambda launch: call("ticket", connection=CONN, grant=GRANT, launch=launch, redeemer="bot-runtime", ttl=600)
    assert ask("launch:1").json()["reason"] == "ticket_launch_taken"
    for i in range(2, rh.TICKETS_PER_ITEM + 1):
        assert ask(f"launch:{i}").status_code == 200
    assert ask("launch:99").json()["reason"] == "tickets_full"


def test_switching_off_after_the_mint_ends_the_ticket(held):
    t = _tix(held).json()["ticket"]
    held.door.b.store.put(rh.state_path(CONN), dict(held.door.side(CONN), state="off"))
    assert _redeem(held, t).json()["reason"] == "connection_off"


def test_expired_tickets_refuse_and_are_swept(held):
    t = _tix(held, ttl=60).json()["ticket"]
    later = datetime.now(timezone.utc) + timedelta(seconds=61)
    held.door.now = lambda: later
    assert _redeem(held, t).json()["reason"] == "ticket_expired"
    assert held.door.sweep_tickets() == 1 and held.door.b.store.get(rh.TICKETS).data["tickets"] == []
    assert held.door.b.store.get(rh.item_tickets_path(CONN)).data["tickets"] == []


@pytest.mark.parametrize("pin", [
    {"host": None, "key_header": None, "ticket_by": ["a"]},                               # the two ticket lists come together
    {"host": None, "key_header": None, "ticket_by": ["a"], "ticket_for": ["a"]},          # nobody both asks and redeems
    {"host": None, "key_header": None, "ticket_by": [], "ticket_for": ["b"]},
    {"host": None, "key_header": None, "ticket_by": ["a"], "ticket_for": ["b"], "hand_out_to": ["a"]},   # no hand-out caller asks tickets
    {"host": "api.example.com", "key_header": None, "ticket_by": ["a"], "ticket_for": ["b"]},
])
def test_bad_ticket_pins_stop_the_boot(tmp_path, pin):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"x": pin}}))
    with pytest.raises(ValueError):
        cx.load_pins(p)
