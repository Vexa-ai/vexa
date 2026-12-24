"""A Connection that runs on its own key (calls/service.py): only the pinned automations, unchanged, through the one
pinned call; the key from its own file, read each time; the answer never kept and never logged."""
from __future__ import annotations

import base64
import copy
import json
import logging
import uuid
from pathlib import Path
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vexa_broker.google import brain_gmail as g
from vexa_broker.connections import catalog as cx, grants as gr
from vexa_broker.calls import declared_call, file as routes_bytes, request as rr, lines as routes_stream, service as sk
from vexa_broker.app import create_app

RUN_AS = "11111111-1111-4111-8111-111111111111"
AUTO = "22222222-2222-4222-8222-222222222222"
MAPPING = "33333333-3333-4333-8333-333333333333"
BROKER_ID = "55555555-5555-4555-8555-555555555555"
COLLECTION = "66666666-6666-4666-8666-666666666666"
GRANT = "44444444-4444-4444-8444-444444444441"
CONN_NODE = "77777777-7777-4777-8777-777777777777"
KEY = "vxbu_a-made-up-service-key-0123456789"
CUSTOMER = "someone@customer.example"
CONN = {"kind": "Connection", "name": "example-accounts", "host": "api.example.test", "auth": "service", "key_header": "X-Brain-Key",
        "calls": {"users.list": {"method": "GET", "path": "/users", "args": ["after", "limit"], "money": False,
                                 "keep": ["after", "users.id", "users.email", "users.erased"]},
                  "users.other": {"method": "GET", "path": "/other", "money": False}}}
BODIES = {AUTO: {"kind": "Automation", "name": "a", "steps": [{"action": "request", "connection": "example-accounts", "call": "users.list"},
                                                              {"action": "request", "connection": "example-accounts", "call": "users.count"}]},
          MAPPING: {"kind": "Mapping", "fields": {"email": "email"}}}


@pytest.fixture
def world(broker, store, monkeypatch, tmp_path):
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "example-accounts": {"host": "api.example.test", "key_header": "X-Brain-Key", "service": {
        "calls": {"users.list": sk.digest(CONN["calls"]["users.list"])}, "run_as": RUN_AS,
        "callers": {AUTO: {"sha256": sk.digest(BODIES[AUTO]), "mapping": MAPPING, "mapping_sha256": sk.digest(BODIES[MAPPING])}}}}})
    sent = []

    def upstream(request):
        sent.append(request)
        return httpx.Response(200, json={"users": [{"id": "7", "email": CUSTOMER, "secret": "x"}, {"id": "8", "erased": True}], "after": "8"})
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(upstream))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: ["93.184.216.34"])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    nodes = {n: {"id": n, "body": json.dumps(b), "vouched": True} for n, b in BODIES.items()}
    nodes[CONN_NODE] = {"id": CONN_NODE, "body": json.dumps(CONN), "vouched": True}
    core = {"status": 200}

    def handler(request):
        if core["status"] != 200:
            return httpx.Response(core["status"])
        if request.url.path == "/v1/walk":
            return httpx.Response(200, json={"results": [{"id": CONN_NODE, "depth": 1}]})
        n = nodes.get(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json=n) if n else httpx.Response(404)
    (tmp_path / "token").write_text("t")
    conns = cx.Connections("http://core:8000", str(tmp_path / "token"), COLLECTION, transport=httpx.MockTransport(handler))
    conns._by_name = {"example-accounts": copy.deepcopy(CONN)}
    conns._ok_at = conns.clock()                  # as if read from the brain just now
    key = Ed25519PrivateKey.generate()
    kept = rr.KeptAnswers(broker)
    door = rr.Door(broker, core_public_key=key.public_key(), boxes={}, broker_id=BROKER_ID, grants=None, kept=kept, cap=g.DraftCap())
    door.connections, door.keys = conns, gr.KeptKeys(broker, grants=None, kept=kept)
    keys = tmp_path / "service-keys"
    keys.mkdir()
    (keys / "example-accounts").write_text(KEY + "\n")
    door.service_keys = str(keys)
    client = TestClient(create_app(broker, routes="brain", door=door))

    def send(call="users.list", run_as=RUN_AS, automation=AUTO, rid=None, args=None, drop=(), **extra):
        req = {"v": 1, "request_id": rid or str(uuid.uuid4()), "connection": "example-accounts", "call": call,
               "args": {"limit": 250} if args is None else args, "as": None, "run_as": run_as,
               "cause": {"automation": automation, "rev": 1, "item": str(uuid.uuid4()), "depth": 1},
               "sent_at": datetime.now(timezone.utc).isoformat(), **extra}
        for k in drop:
            req.pop(k)
        body = json.dumps(req).encode()
        sig = base64.urlsafe_b64encode(key.sign(body)).rstrip(b"=").decode()
        return client.post("/request", content=body, headers={"Brain-Signature": "ed25519=" + sig})
    send.door, send.kept, send.nodes, send.core, send.keys, send.conn = door, kept, nodes, core, keys / "example-accounts", conns._by_name
    send.conns = conns
    return send, sent


def refused(r, why):
    assert r.status_code == 200 and r.json()["status"] == "refused" and r.json()["reason"] == why, r.text


def test_a_pinned_automation_reads_with_the_connections_own_key(world):
    send, sent = world
    a = send().json()
    assert a["status"] == "ok" and a["answer"] == {"users": [{"id": "7", "email": CUSTOMER}, {"id": "8", "erased": True}], "after": "8"}
    assert len(sent) == 1 and sent[0].headers["x-brain-key"] == KEY and sent[0].url.path == "/users"
    assert sent[0].headers["host"] == "api.example.test" and "authorization" not in sent[0].headers


def test_the_answer_is_never_kept_and_nothing_of_it_is_logged(world, caplog, capsys):
    send, sent = world
    rid = str(uuid.uuid4())
    with caplog.at_level(logging.DEBUG):
        send(rid=rid)
        send(rid=rid)
    assert len(sent) == 2 and send.kept._index() == {} and send.door.b.store.get("brain-answer-" + rid) is None
    out = capsys.readouterr()
    ours = out.out + out.err + "\n".join(r.getMessage() for r in caplog.records)
    assert "service_answered" in ours and CUSTOMER not in ours and KEY not in ours


@pytest.mark.parametrize("how", [{"automation": GRANT}, {"run_as": GRANT}, {"as": RUN_AS, "grant": GRANT}, {"grant": GRANT}])
def test_anyone_else_is_refused(world, how):
    send, sent = world
    refused(send(**how), "service_caller")
    assert sent == []


def test_a_caller_with_its_own_run_as_runs_only_as_that(world, monkeypatch):
    # a caller's own run_as stands in for the pin's: that identity is served, the pin's run_as (and anyone else) refused
    send, sent = world
    pin = cx.PINS["example-accounts"]
    caller = dict(pin["service"]["callers"][AUTO], run_as=GRANT)
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "example-accounts": dict(pin, service=dict(pin["service"], callers={AUTO: caller}))})
    refused(send(), "service_caller")                                   # the pin's run_as is not this caller's
    assert sent == []
    assert send(run_as=GRANT).json()["status"] == "ok"
    assert len(sent) == 1


def test_a_person_is_refused_at_every_other_door(world):
    send, sent = world
    refused(send(**{"as": RUN_AS}, grant=GRANT, drop=("run_as", "cause")), "service_caller")
    with pytest.raises(gr.Refused) as e:
        send.door.run_listed({"call": "users.list", "args": {}, "as": RUN_AS, "grant": GRANT}, dict(CONN, auth="person"))
    assert e.value.reason == "service_connection"
    base = {"v": 1, "connection": "example-accounts", "call": "users.list", "args": {}, "as": RUN_AS, "grant": GRANT,
            "sent_at": "2026-12-11T10:00:00Z"}
    for door, sid in ((routes_stream.StreamDoor(send.door), "stream_id"), (routes_bytes.BytesDoor(send.door), "bytes_id")):
        with pytest.raises(gr.Refused) as e:
            door.checked(dict(base, **{sid: GRANT}))
        assert e.value.reason == "not_a_person_connection"           # a service pin is refused before its calls are looked at
    assert sent == []


@pytest.mark.parametrize("which", [AUTO, MAPPING])
def test_a_changed_automation_or_mapping_is_refused(world, which):
    send, sent = world
    good = send.nodes[which]
    for node, why in ((dict(good, body=json.dumps(dict(BODIES[which], name="edited"))), "service_caller_changed"),
                      (dict(good, vouched=False), "service_caller_unseen"), (dict(good, ended=True), "service_caller_unseen"),
                      (dict(good, id=GRANT), "service_caller_unseen"), (dict(good, body="not json"), "service_caller_unseen"),
                      (None, "service_caller_unseen")):
        if node is None:
            send.nodes.pop(which)
        else:
            send.nodes[which] = node
        refused(send(), why)
    assert sent == []
    send.nodes[which] = dict(good, body=BODIES[which])              # a body already parsed, in any order, is the same body
    assert send().json()["status"] == "ok"


def test_the_core_not_answering_is_failed_and_nothing_is_sent(world):
    send, sent = world
    send.core["status"] = 503
    a = send().json()
    assert a["status"] == "failed" and a["reason"] == "core_unavailable" and sent == []


def test_only_the_pinned_call_on_its_pinned_path(world):
    send, sent = world
    refused(send(call="users.other", args={}), "undeclared_call")
    refused(send(args={"limit": 1, "url": "https://evil.example"}), "undeclared_argument")
    for edit in ({"path": "/u/{id}"}, {"method": "POST"}, {"answer": "bytes"}):
        c = copy.deepcopy(CONN)
        c["calls"]["users.list"].update(edit)
        send.conn["example-accounts"] = c
        refused(send(), "service_call")
    c = copy.deepcopy(CONN)
    c["calls"]["users.list"]["path"] = "/admin"                     # another path is another declaration: not the pinned hash
    send.conn["example-accounts"] = c
    refused(send(), "service_call_changed")
    for edit in ({"host": "evil.example.test"}, {"key_header": "X-Other"}, {"auth": "person"}, {"auth": "none"}):
        send.conn["example-accounts"] = dict(copy.deepcopy(CONN), **edit)
        refused(send(), "undeclared_connection")
    send.conn.clear()
    refused(send(), "undeclared_connection")
    assert sent == []


def test_the_key_is_read_each_time_and_none_means_no_call(world):
    send, sent = world
    send.keys.write_text("vxbu_the-new-key-after-a-renewal-000000")
    assert send().json()["status"] == "ok" and sent[-1].headers["x-brain-key"].startswith("vxbu_the-new")
    for bad in ("", "short", "two words of a key that is long enough", "a" * 2000, "é" * 40):
        send.keys.write_text(bad)
        refused(send(), "no_service_key")
    send.keys.unlink()
    refused(send(), "no_service_key")
    send.door.service_keys = ""
    refused(send(), "no_service_key")
    assert len(sent) == 1


@pytest.mark.parametrize("edit", [{"calls": {}}, {"calls": {"users.list": "/users"}}, {"calls": {"users.list": {"path": "/u/{id}", "sha256": "a" * 64}}},
                                  {"calls": {"users.list": {"path": "/users", "sha256": "a" * 64}}}, {"calls": {"users.list": "a"}}, {"key": ""}, {"key": 1}, {"run_as": "x"}, {"callers": {}}, {"extra": 1},
                                  {"callers": {"x": {"sha256": "a" * 64, "mapping": AUTO, "mapping_sha256": "a" * 64}}},
                                  {"callers": {AUTO: {"sha256": "a", "mapping": AUTO, "mapping_sha256": "a" * 64}}},
                                  {"callers": {AUTO: {"sha256": "a" * 64}}},
                                  {"callers": {AUTO: {"sha256": "a" * 64, "mapping": AUTO, "mapping_sha256": "a" * 64, "run_as": "x"}}},
                                  {"callers": {AUTO: {"sha256": "a" * 64, "mapping": AUTO, "mapping_sha256": "a" * 64, "other": GRANT}}}])
def test_a_bad_service_pin_stops_the_boot(tmp_path, edit):
    good = cx.load_pins(Path(__file__).with_name("connection_pins.example.json"))["example-accounts"]
    p = tmp_path / "pins.json"
    for pin in (dict(good, service=dict(good["service"], **edit)), dict(good, hand_out_to=["browser-host"])):
        p.write_text(json.dumps({"contract": "connection_pins.v1", "connections": {"example-accounts": pin}}))
        with pytest.raises(ValueError):
            cx.load_pins(p)


@pytest.mark.parametrize("edit", [{"keep": ["after", "users.id", "users.email", "users.erased", "users.secret"]}, {"keep": ["users"]},
                                  {"fixed": {"query": "all"}}, {"args": ["after", "limit", "expand"]}, {"query": {"a": "b"}},
                                  {"cap": {"n": 10000, "per": "second"}}])
def test_a_pinned_call_asks_for_and_keeps_only_what_was_reviewed(world, edit):
    send, sent = world
    c = copy.deepcopy(CONN)
    c["calls"]["users.list"].update(edit)
    send.conn["example-accounts"] = c
    refused(send(), "service_call_changed")
    assert sent == []


def test_a_call_that_keeps_everything_is_refused_even_when_pinned(world):
    send, sent = world
    c = copy.deepcopy(CONN)
    c["calls"]["users.list"].pop("keep")
    send.conn["example-accounts"] = c
    cx.PINS["example-accounts"]["service"]["calls"]["users.list"] = sk.digest(c["calls"]["users.list"])
    refused(send(), "service_call")
    assert sent == []


def test_a_key_of_the_wrong_kind_is_never_sent(world):
    send, sent = world
    cx.PINS["example-accounts"]["service"]["key"] = "rk_live_"
    for key in ("sk_live_a-full-key-0123456789", "xrk_live_a-key-0123456789", KEY):
        send.keys.write_text(key)
        refused(send(), "no_service_key")
    assert sent == []
    send.keys.write_text("rk_live_a-limited-key-0123456789")
    assert send().json()["status"] == "ok" and len(sent) == 1


# ---- the declaration is the brain's, used only while it is current --------------------------------------
@pytest.fixture
def clock(world):
    send, _ = world
    t = [1000.0]
    send.conns.clock = lambda: t[0]
    send.conns._ok_at = t[0]
    return t


def test_the_brain_never_read_since_boot_refuses_and_sends_nothing(world, clock):
    send, sent = world
    send.conns._ok_at = None
    send.core["status"] = 503
    refused(send(), "declaration_unread")
    assert sent == []


def test_a_failed_read_refuses_at_once_and_the_next_use_reads_a_core_that_is_back(world, clock, capsys):
    send, sent = world
    send.core["status"] = 503
    send.conns.refresh()                                              # the follower's read fails: the last good read is not used
    refused(send(), "declaration_unread")
    assert "declaration_unread" in capsys.readouterr().out            # a fault in the log
    send.core["status"] = 200
    refused(send(), "declaration_unread")                             # read again at most once per REREAD s
    clock[0] += cx.REREAD
    assert send().json()["status"] == "ok" and len(sent) == 1         # read now, from the brain, and run


def test_a_read_older_than_fresh_is_not_used_when_the_brain_does_not_answer(world, clock):
    send, sent = world
    assert send().json()["status"] == "ok"
    clock[0] += cx.FRESH + 1
    send.core["status"] = 503
    refused(send(), "declaration_unread")
    assert len(sent) == 1


def test_a_brief_core_restart_between_two_follower_reads_changes_nothing(world, clock):
    send, sent = world
    clock[0] += cx.EVERY                                              # the core restarted between two reads; the follower read fine
    assert send().json()["status"] == "ok"


def test_a_call_whose_declaration_differs_from_its_pin_is_refused_and_the_others_run(world, capsys):
    send, sent = world
    more = {"method": "GET", "path": "/users/count", "money": False, "keep": ["count"]}
    pin = cx.PINS["example-accounts"]["service"]["calls"]
    pin["users.count"] = sk.digest(more)
    c = copy.deepcopy(CONN)
    c["calls"]["users.count"] = more
    c["calls"]["users.list"]["keep"].append("users.password")        # an edit in the brain, not reviewed
    send.conn["example-accounts"] = c
    refused(send(), "service_call_changed")
    assert "declaration_not_pinned" in capsys.readouterr().out
    assert send(call="users.count", args={}).json()["status"] == "ok" and [r.url.path for r in sent] == ["/users/count"]


def test_the_declaration_read_from_the_brain_is_what_runs(world, clock):
    """the call, its arguments and its kept fields are the Connection node's, read by the follower: nothing of them is in the image"""
    send, sent = world
    send.conn.clear()
    clock[0] += cx.FRESH + 1                                          # stale: the next use reads the brain
    a = send().json()
    assert a["status"] == "ok" and a["answer"]["users"][0] == {"id": "7", "email": CUSTOMER} and sent[-1].url.path == "/users"
    assert send.conns.node_of("example-accounts") == CONN_NODE


def test_a_pinned_call_its_pinned_automation_does_not_request_runs_for_nobody(world):
    """a call pinned before any caller of it: no pinned automation names it, so none runs it"""
    send, sent = world
    extra = {"method": "GET", "path": "/users/extra", "money": False, "keep": ["id"]}
    cx.PINS["example-accounts"]["service"]["calls"]["users.extra"] = sk.digest(extra)
    send.conn["example-accounts"]["calls"]["users.extra"] = extra
    refused(send(call="users.extra", args={}), "service_caller")
    assert sent == []


# ---- key_from: a pin may read the key of another pin of the same upstream (the reviewed pin file only) ---------------------------
LENDER_KEY = "vxbu_a-made-up-lender-key-0123456789"


@pytest.fixture
def lender(world):
    """example-lender: another service pin of the same host and key header, with its own key file"""
    send, sent = world
    cx.PINS["example-lender"] = {"host": "api.example.test", "key_header": "X-Brain-Key", "service": {
        "calls": {"users.other": "a" * 64}, "run_as": RUN_AS,
        "callers": {MAPPING: {"sha256": "b" * 64, "mapping": MAPPING, "mapping_sha256": "c" * 64}}}}
    (send.keys.parent / "example-lender").write_text(LENDER_KEY + "\n")
    return send, sent


def test_a_pin_with_key_from_reads_its_lenders_key(lender):
    send, sent = lender
    cx.PINS["example-accounts"]["service"]["key_from"] = "example-lender"
    send.keys.unlink()                                             # its own file is not read at all
    assert send().json()["status"] == "ok" and sent[-1].headers["x-brain-key"] == LENDER_KEY


def test_key_from_on_the_connection_body_in_the_brain_is_ignored(lender):
    """only the sealed pin file chooses the key file: a Connection node that says key_from (top level or in its service block) changes nothing"""
    send, sent = lender
    send.conn["example-accounts"]["key_from"] = "example-lender"
    send.conn["example-accounts"]["service"] = {"key_from": "example-lender"}
    assert send().json()["status"] == "ok" and sent[-1].headers["x-brain-key"] == KEY
    send.keys.unlink()                                             # no own key: refused, never the lender's
    refused(send(), "no_service_key")
    assert len(sent) == 1


def test_the_borrowed_key_is_held_to_the_pins_key_shape(lender):
    send, sent = lender
    cx.PINS["example-accounts"]["service"].update(key_from="example-lender", key="rk_live_")
    lent = send.keys.parent / "example-lender"
    for key in (LENDER_KEY, "sk_live_a-full-key-0123456789", "rk_live_short"):
        lent.write_text(key)
        refused(send(), "no_service_key")
    assert sent == []
    lent.write_text("rk_live_a-limited-key-0123456789")
    assert send().json()["status"] == "ok" and sent[-1].headers["x-brain-key"] == "rk_live_a-limited-key-0123456789"


def _two(borrower_edit=None, lender_edit=None, borrower_service=None, lender_service=None, key_from="lender-pin", extra=None):
    svc = {"calls": {"users.list": "a" * 64}, "run_as": RUN_AS,
           "callers": {AUTO: {"sha256": "b" * 64, "mapping": MAPPING, "mapping_sha256": "c" * 64}}}
    lender = dict({"host": "api.example.test", "key_header": "X-Brain-Key"}, service=dict(svc, **(lender_service or {})),
                  **(lender_edit or {}))
    borrower = dict({"host": "api.example.test", "key_header": "X-Brain-Key"},
                    service=dict(svc, key_from=key_from, **(borrower_service or {})), **(borrower_edit or {}))
    return {"contract": "connection_pins.v1", "connections": {"lender-pin": lender, "borrower-pin": borrower, **(extra or {})}}


def test_a_pin_file_with_a_good_key_from_loads(tmp_path):
    p = tmp_path / "pins.json"
    for good in (_two(), _two(lender_service={"key": "rk_live_"}, borrower_service={"key": "rk_live_"}),
                 _two(borrower_service={"key": "rk_live_"})):
        p.write_text(json.dumps(good))
        assert cx.load_pins(p)["borrower-pin"]["service"]["key_from"] == "lender-pin"


@pytest.mark.parametrize("bad", [
    _two(key_from="nobody"),                                                          # not a pin of this file
    _two(key_from="borrower-pin"),                                                    # itself
    _two(key_from=7),
    _two(lender_edit={"host": "api.stripe.com"}),                                     # another upstream: not its key to borrow
    _two(lender_edit={"key_header": None}),                                           # the same host, another way to send it
    _two(lender_service={"key_from": "third-pin"},                                    # a chain
         extra={"third-pin": {"host": "api.example.test", "key_header": "X-Brain-Key", "service": {
             "calls": {"users.list": "a" * 64}, "run_as": RUN_AS,
             "callers": {AUTO: {"sha256": "b" * 64, "mapping": MAPPING, "mapping_sha256": "c" * 64}}}}}),
    _two(key_from="plain-pin", extra={"plain-pin": {"host": "api.example.test", "key_header": "X-Brain-Key"}}),   # no key of its own
    _two(lender_service={"key": "rk_live_"}),                                         # the lender's limited-key shape dropped
    _two(lender_service={"key": "rk_live_"}, borrower_service={"key": "rk_"}),
])
def test_a_bad_key_from_stops_the_boot_by_name(tmp_path, bad):
    p = tmp_path / "pins.json"
    p.write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="bad key_from 'borrower-pin'"):
        cx.load_pins(p)


GQL = {"method": "POST", "path": "/graphql", "fixed": {"query": "query($after: String) { repository(owner: \"o\", name: \"r\") { id } }"},
       "args": ["variables.after"], "keep": ["data.repository.id"]}


def test_a_post_is_only_a_fixed_graphql_read():
    assert sk.read_query(GQL)
    assert sk.read_query(dict(GQL, fixed={"query": "{ viewer { login } }"}, args=[]))
    assert sk.read_query(dict(GQL, fixed={"query": "query { a(s: \"{\") { b } }"}))
    for edit in ({"fixed": {"query": "mutation { addStar(input: {}) { clientMutationId } }"}},
                 {"fixed": {"query": "query { a } mutation { b }"}}, {"fixed": {"query": "sub" + "scription { x }"}},
                 {"fixed": {"query": "query { a } query { b }"}}, {"fixed": {"query": "{ a } { b }"}}, {"fixed": {"query": "query { a }}"}},
                 {"fixed": {"query": "query { a(s: \"}\") { b } } x { c }"}}, {"fixed": {"query": "query { a } émutation { b }"}},
                 {"fixed": {"query": "query { a } 1MUTATION { b }"}},
                 {"fixed": {"query": "query { a } # \"\n x { b }"}}, {"fixed": {"query": "query { a(s: \"\"\"}\"\"\") { b } }"}},
                 {"fixed": {"query": "query { a }", "variables": {"x": 1}}}, {"fixed": {"query": 1}}, {"fixed": {}}, {"fixed": None},
                 {"args": ["after"]}, {"args": ["query"]}, {"args": ["variables."]}, {"args": "variables.after"},
                 {"body": {"query": "{a}"}}, {"query": {"a": "b"}}):
        assert not sk.read_query(dict(GQL, **edit)), edit


def test_a_post_that_is_not_a_fixed_read_is_refused_even_when_pinned(world):
    send, sent = world
    for edit in ({"method": "POST"}, {"method": "POST", "fixed": {"query": "mutation { x }"}}, {"method": "PUT", "fixed": GQL["fixed"]},
                 {"method": "DELETE"}):
        c = copy.deepcopy(CONN)
        c["calls"]["users.list"].update(edit)
        send.conn["example-accounts"] = c
        cx.PINS["example-accounts"]["service"]["calls"]["users.list"] = sk.digest(c["calls"]["users.list"])
        refused(send(), "service_call")
    assert sent == []
