"""The Grant check for any Connection; the follower that ends a kept key;
a Grant's sign-in from a Connection's sign-in block, ending with a key from a call. Also: a sign-in that comes back as another
address keeps nothing; two sign-ins at once for one Grant make one call and one key; a revoked Grant's key is deleted within a
minute (one follower pass); the broker writes no `active` in this image."""
from __future__ import annotations

import base64
import copy
import json
import threading
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from vexa_broker.connections import catalog as cx, grants as gr
from vexa_broker.calls import declared_call
from vexa_broker.connect import sign_in as si
from vexa_broker.google.token_client import TOKEN_URL, token_client
from vexa_broker.hooks.connection_hooks import ConnectionHooks
from conftest import STRIPE
from test_declared_connection import (AUTO, BROKER_ID, FEED, GRANT, OTHER, PERSON, PUBLIC_IP, Conns, FakeCore)

NOW = datetime.now(timezone.utc)
CLIENT = {"client_id": "fixture-client.apps.googleusercontent.com", "client_secret": "fixture-client-secret"}
REDIRECT = "https://app.example.test/api/auth/callback/google"
CONN = copy.deepcopy(FEED)
CONN["sign_in"] = {"authorize": "https://accounts.google.com/o/oauth2/v2/auth", "signed_in": {"field": "email", "value": "person@example.test"},
                   "key": {"call": "connect", "field": "key", "account": "user_id"}}
CONN["calls"]["connect"] = {"method": "POST", "path": "/connect", "args": ["id_token"], "fixed": {"provider": "google"},
                            "money": False, "keep": ["user_id", "key"]}


def req(**kw):
    return {"connection": "example-feed", "call": "items.list", "as": PERSON, "grant": GRANT, **kw}


@pytest.mark.parametrize("change,reason", [
    (dict(by=OTHER), "grant_void"),
    (dict(connection="example-other"), "grant_mismatch"),
    (dict(calls=["item.get"]), "grant_call"),
    (dict(calls=["items.gone"]), "grant_call_undeclared"),
    (dict(days=400), "grant_expired"),
    (dict(written=NOW - timedelta(days=100), days=90), "grant_expired"),
    (dict(state=None), "grant_inactive"),
    (dict(state_by=OTHER), "grant_inactive"),
    (dict(state="revoked"), "grant_inactive"),
])
def test_the_grant_check_refuses(change, reason):
    core = FakeCore()
    core.add(GRANT, **change)
    grant, states = core.fetch(GRANT)
    with pytest.raises(gr.Refused) as e:
        gr.check(request=req(), grant=grant, states=states, connection=FEED, broker_id=BROKER_ID, now=NOW)
    assert e.value.reason == reason


def test_the_grant_check_passes_with_or_without_run_as_and_compares_run_as_only_when_given():
    core = FakeCore()
    core.add(GRANT)
    grant, states = core.fetch(GRANT)
    assert gr.check(request=req(), grant=grant, states=states, connection=FEED, broker_id=BROKER_ID, now=NOW)
    assert gr.check(request=req(run_as=AUTO), grant=grant, states=states, connection=FEED, broker_id=BROKER_ID, now=NOW)
    with pytest.raises(gr.Refused, match="grant_run_as"):
        gr.check(request=req(run_as=OTHER), grant=grant, states=states, connection=FEED, broker_id=BROKER_ID, now=NOW)
    revoked_later = [{"by": PERSON, "body": {"kind": "grant", "state": "revoked"}}] + states
    with pytest.raises(gr.Refused, match="grant_inactive"):
        gr.check(request=req(), grant=grant, states=revoked_later, connection=FEED, broker_id=BROKER_ID, now=NOW)


def test_calls_of_one_grant_need_the_same_from_the_sign_in():
    conn = copy.deepcopy(FEED)
    conn["calls"]["item.get"]["needs"] = ["scope.a"]
    core = FakeCore()
    core.add(GRANT, calls=["items.list", "item.get"])
    grant, states = core.fetch(GRANT)
    with pytest.raises(gr.Refused, match="grant_mixed_calls"):
        gr.check(request=req(), grant=grant, states=states, connection=conn, broker_id=BROKER_ID, now=NOW)


# ---- the follower ------------------------------------------------------------------------------------------------------
class Kept:
    def __init__(self):
        self.dropped = []

    def drop_grant(self, gid):
        self.dropped.append(gid)


def test_a_revoked_gone_or_expired_grants_key_is_deleted_in_one_pass(broker, store):
    core, kept = FakeCore(), Kept()
    ids = [str(uuid.uuid4()) for _ in range(4)]
    core.add(ids[0])                                   # live: kept
    core.add(ids[1], state="revoked")                  # revoked
    core.add(ids[3], written=NOW - timedelta(days=91))  # expires reached (90 days)
    keys = gr.KeptKeys(broker, grants=core, kept=kept)
    for gid in ids:                                    # ids[2]: the Grant is gone
        keys.keep(gid, "example-feed", "k-" + gid, PERSON)
    assert keys.tick() == 3
    assert keys.has(ids[0]) and not any(keys.has(g) for g in ids[1:])
    assert sorted(kept.dropped) == sorted(ids[1:])
    assert keys.get(ids[0], "example-feed") == "k-" + ids[0]
    with pytest.raises(gr.Refused, match="grant_inactive"):
        keys.get(ids[0], "another-connection")


def test_the_hook_a_call_made_ends_with_the_persons_last_key_for_the_connection(broker, store):
    core, hooks = FakeCore(), ConnectionHooks(broker, "https://broker.example.test")
    conn = {**FEED, "hook": {"scheme": "hmac", "spec": STRIPE["spec"]}}
    first, second, others = (str(uuid.uuid4()) for _ in range(3))
    keys = gr.KeptKeys(broker, grants=core)
    keys.end_hook = hooks.end
    for gid, person in ((first, PERSON), (second, PERSON), (others, OTHER)):
        core.add(gid, person=person)
        keys.keep(gid, "example-feed", "k", person)
        hooks.ensure(person, conn)
    store.put(gr.INDEX, {"grants": {**store.get(gr.INDEX).data["grants"], second: "example-feed"}})      # as it was kept before the index named the person

    def living():
        return {row["actor"] for row in broker.sql("SELECT actor FROM hooks WHERE revoked=0", rows=True)}

    core.add(first, state="revoked")
    assert keys.tick() == 1 and living() == {PERSON, OTHER}    # the other key of this person still needs it
    core.grants.pop(second)                                    # gone altogether: the index knows whose it was
    assert keys.tick() == 1 and living() == {OTHER}
    assert len([path for path in store.rows if path.startswith("hooks/")]) == 1


def test_a_core_that_does_not_answer_ends_nothing(broker):
    class Down:
        def fetch(self, gid):
            raise gr.Failed("core_unavailable", 30)
    keys = gr.KeptKeys(broker, grants=Down())
    keys.keep(GRANT, "example-feed", "k", PERSON)
    assert keys.tick() == 0 and keys.has(GRANT)


# ---- sign-in -------------------------------------------------------------------------------------------------------------
def id_token(**claims):
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return part({"alg": "RS256"}) + "." + part({"aud": CLIENT["client_id"], "email": "person@example.test", **claims}) + ".sig"


class Service:
    """Google's token address (the broker's guarded token client) and the made-up Connection's connect route."""

    def __init__(self):
        self.requests, self.claims, self.lock = [], {}, threading.Lock()

    def handler(self, request: httpx.Request):
        with self.lock:
            self.requests.append(request)
        if request.url.host == "oauth2.googleapis.com" and request.url.path == "/token":
            return httpx.Response(200, json={"id_token": id_token(**self.claims), "access_token": "at-dropped", "expires_in": 3600})
        if request.url.path == "/connect":
            assert "x-api-key" not in request.headers and "authorization" not in request.headers
            body = json.loads(request.content)
            assert body["provider"] == "google" and body["id_token"].count(".") == 2
            return httpx.Response(200, json={"user_id": 7, "key": "issued-own-key", "key_expires_at": "2027-11-27T00:00:00Z"})
        return httpx.Response(404)


class Writer:
    """the core as the broker's identity writes into it: every fact, and a 409 for a hook fact seen before"""

    def __init__(self):
        self.facts, self.fail, self.seen = [], False, set()

    def add_fact(self, node, body, source, *, once=False):
        if self.fail:
            raise gr.Failed("core_unavailable", 30)
        if once and (node, body.get("event_id")) in self.seen:
            return
        self.seen.add((node, body.get("event_id")))
        self.facts.append((node, body, source))


CONN_NODE = "77777777-7777-4777-8777-777777777777"


@pytest.fixture
def flow(broker, monkeypatch):
    svc = Service()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(svc.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [PUBLIC_IP])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    core = FakeCore()
    core.add(GRANT, state=None)
    keys = gr.KeptKeys(broker, grants=core)
    conns = Conns(CONN)
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS.get("example-feed", {"host": FEED["host"], "key_header": FEED["key_header"]}), "calls": {c: cx.digest(d) for c, d in CONN["calls"].items()}})   # its calls pinned
    conns.node_of = lambda name: CONN_NODE if name == "example-feed" else None
    writer = Writer()
    s = si.SignIn(broker, connections=conns, grants=core, keys=keys, client=lambda: dict(CLIENT),
                  redirect=lambda: REDIRECT, writer=writer, broker_id=BROKER_ID,
                  token_transport=httpx.MockTransport(svc.handler))
    keys.pending = s.retry
    s.writer_log = writer
    who = {"actor": PERSON, "session": "browser-session", "role": "human"}
    return s, svc, core, keys, who


def _state(url):
    return parse_qs(urlsplit(url).query)


def test_start_goes_where_the_connection_says_and_asks_for_identity_only(flow):
    s, svc, core, keys, who = flow
    a = s.start(GRANT, who)
    q = _state(a["authorize_url"])
    assert a["authorize_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert q["scope"] == ["openid email"] and "login_hint" not in q
    assert "prompt" not in q and "access_type" not in q and q["state"][0].startswith("vxc_")
    assert q["code_challenge_method"] == ["S256"] and q["client_id"] == [CLIENT["client_id"]]


def test_start_asks_for_more_only_when_a_call_needs_it(flow):
    s, svc, core, keys, who = flow
    s.connections.by["example-feed"]["calls"]["items.list"]["needs"] = ["scope.read"]
    for c in s.connections.by["example-feed"]["calls"].values():
        c["needs"] = ["scope.read"]
    q = _state(s.start(GRANT, who)["authorize_url"])
    assert q["scope"] == ["openid email scope.read"] and q["prompt"] == ["consent"]


@pytest.mark.parametrize("change,who_change,reason", [
    (dict(by=OTHER), {}, "grant_void"),
    (dict(state="active"), {}, "grant_already_active"),
    (dict(state="revoked"), {}, "grant_inactive"),
    ({}, {"role": "vexa"}, "person_only"),
])
def test_start_refuses(flow, change, who_change, reason):
    s, svc, core, keys, who = flow
    core.add(GRANT, **({"state": None} | change))
    with pytest.raises(gr.Refused) as e:
        s.start(GRANT, {**who, **who_change})
    assert e.value.reason == reason


def test_a_sign_in_ends_with_a_key_then_active_then_the_connect_event(flow):
    s, svc, core, keys, who = flow
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    assert s.owns(state)
    assert s.complete(who, state, "the-code", "") == {"status": "connected", "connection_id": GRANT}
    assert keys.get(GRANT, "example-feed") == "issued-own-key"
    token_req = svc.requests[0]
    form = parse_qs(token_req.content.decode())
    assert token_req.url.host == "oauth2.googleapis.com" and form["code_verifier"] and form["grant_type"] == ["authorization_code"]
    (n1, active, src1), (n2, event, src2) = s.writer_log.facts
    assert n1 == GRANT and active["kind"] == "grant" and active["state"] == "active" and src1 == "broker:example-feed"
    assert n2 == CONN_NODE and src2 == "broker:example-feed"
    assert event == {"kind": "hook", "connection": "example-feed", "event_id": "connect:" + GRANT,
                     "body": {"event_type": "grant.connected", "person": PERSON, "grant": GRANT, "account": 7}}
    assert not s.owns(state)                            # one use
    with pytest.raises(gr.Refused, match="consent_state"):
        s.complete(who, state, "the-code", "")


def test_a_sign_in_that_comes_back_as_another_address_keeps_nothing(flow):
    s, svc, core, keys, who = flow
    svc.claims = {"email": "someone.else@example.test"}
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    with pytest.raises(gr.Refused, match="account_mismatch"):
        s.complete(who, state, "the-code", "")
    assert not keys.has(GRANT) and not any(r.url.path == "/connect" for r in svc.requests)


def test_a_sign_in_for_another_client_or_session_keeps_nothing(flow):
    s, svc, core, keys, who = flow
    svc.claims = {"aud": "another-client"}
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    with pytest.raises(gr.Refused, match="sign_in_refused"):
        s.complete(who, state, "the-code", "")
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    with pytest.raises(gr.Refused, match="consent_state"):
        s.complete({**who, "session": "another"}, state, "the-code", "")
    assert not keys.has(GRANT)


def test_two_sign_ins_at_once_for_one_grant_make_one_call_and_one_key(flow):
    s, svc, core, keys, who = flow
    states = [_state(s.start(GRANT, who)["authorize_url"])["state"][0] for _ in range(2)]
    out = []

    def go(st):
        try:
            out.append(s.complete(who, st, "the-code", ""))
        except gr.Refused as e:
            out.append(e.reason)
    ts = [threading.Thread(target=go, args=(st,)) for st in states]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(map(str, out)) == sorted([str({"status": "connected", "connection_id": GRANT}), "grant_already_active"])
    assert sum(1 for r in svc.requests if r.url.path == "/connect") == 1
    assert sum(1 for r in svc.requests if r.url.path == "/token") == 1


@pytest.mark.parametrize("says,reason", [
    ((200, {"user_id": 7, "is_admin": False}), None),
    ((200, {"user_id": 7, "is_admin": True}), "key_too_wide"),
    ((200, {"user_id": 7}), "key_too_wide"),                     # not said is not no
    ((401, {}), "key_refused"),
])
def test_a_key_of_ones_own_is_kept_only_when_the_service_says_whose_it_is_and_it_is_no_administrators(flow, monkeypatch, says, reason):
    s, svc, core, keys, who = flow
    conn = copy.deepcopy(s.connections.by["example-feed"])
    monkeypatch.setitem(s.connections.by, "example-feed", conn)
    with pytest.raises(gr.Refused, match="no_own_key"):
        s.with_key(GRANT, who, "a-made-up-key")
    del conn["sign_in"]["signed_in"]                              # never beside it: such a key says nothing of who signed in
    conn["sign_in"]["own_key"] = {"call": "whose", "account": "user_id", "refused": ["is_admin"], "says": "It may do all that you may."}
    conn["calls"]["whose"] = {"method": "GET", "path": "/auth/me", "keep": ["user_id", "is_admin"]}
    assert cx.fits(conn) == ""
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS["example-feed"], "calls": {c: cx.digest(d) for c, d in conn["calls"].items()}})
    asked = []
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(lambda r: asked.append(r) or httpx.Response(says[0], json=says[1])))
    if reason:
        with pytest.raises(gr.Refused, match=reason):
            s.with_key(GRANT, who, "a-made-up-key")
        assert not keys.has(GRANT) and not s.writer_log.facts
        return
    assert s.with_key(GRANT, who, "a-made-up-key") == {"status": "connected", "connection_id": GRANT}
    assert keys.get(GRANT, "example-feed") == "a-made-up-key" and [r.url.path for r in asked] == ["/auth/me"]
    assert [f[1].get("state") or f[1]["body"]["account"] for f in s.writer_log.facts] == ["active", 7]
    with pytest.raises(gr.Refused, match="grant_already_active"):
        s.with_key(GRANT, who, "another-made-up-key")


def test_the_id_token_and_the_key_are_in_no_log_line(flow, caplog, capsys):
    import logging
    caplog.set_level(logging.DEBUG)
    s, svc, core, keys, who = flow
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    s.complete(who, state, "the-code", "")
    out = capsys.readouterr().out + caplog.text
    assert "grant_key_kept" in out and "issued-own-key" not in out and ".sig" not in out and CLIENT["client_secret"] not in out


def test_the_authorize_route_starts_a_sign_in_for_a_connection_with_a_sign_in_block(broker, keys, monkeypatch):
    from pathlib import Path
    from fastapi.testclient import TestClient
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from vexa_broker.door import assertion
    from vexa_broker.calls import mail_form, request as rr
    from vexa_broker.app import create_app
    core = FakeCore()
    core.add(GRANT, state=None, by="product-user", person="product-user")
    door = rr.Door(broker, core_public_key=Ed25519PrivateKey.generate().public_key(), broker_id=BROKER_ID,
                   grants=core, kept=rr.KeptAnswers(broker), cap=mail_form.DraftCap())
    door.connections = Conns(CONN)
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS.get("example-feed", {"host": FEED["host"], "key_header": FEED["key_header"]}), "calls": {c: cx.digest(d) for c, d in CONN["calls"].items()}})   # its calls pinned
    door.keys = gr.KeptKeys(broker, grants=core)
    door.sign_in = si.SignIn(broker, connections=door.connections, grants=core, keys=door.keys, client=broker.google,
                             redirect=broker.redirect)
    client = TestClient(create_app(broker, routes="brain", door=door))
    path = "/api/broker-grants/%s/authorize" % GRANT
    h = assertion.sign(Path(keys["human"]).read_bytes().strip(), role="human", actor="product-user",
                       session="browser-session", method="POST", path=path, body=b"")
    r = client.post(path, headers={assertion.HEADER: h})
    assert r.status_code == 200, r.text
    q = _state(r.json()["authorize_url"])
    assert r.json()["authorize_url"].startswith("https://accounts.google.com/o/oauth2/v2/auth?") and "login_hint" not in q
    assert broker.sign_in is door.sign_in


def test_a_connect_event_the_core_does_not_take_is_written_on_the_next_pass_once(flow):
    s, svc, core, keys, who = flow
    real = s.writer_log.add_fact
    calls = []

    def flaky(node, body, source, *, once=False):
        calls.append(body.get("event_id"))
        if body.get("kind") == "hook" and len(calls) < 3:
            raise gr.Failed("core_unavailable", 30)
        return real(node, body, source, once=once)
    s.writer_log.add_fact = flaky
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    s.complete(who, state, "the-code", "")
    assert [b["kind"] for _, b, _ in s.writer_log.facts] == ["grant"]
    core.add(GRANT)                                    # the Grant is active now (as the core would answer)
    keys.tick()
    assert [b["kind"] for _, b, _ in s.writer_log.facts] == ["grant", "hook"]
    keys.tick()                                        # nothing pending: nothing written again
    s.retry()
    assert [b["kind"] for _, b, _ in s.writer_log.facts] == ["grant", "hook"]
    assert s.connect_event(GRANT, "example-feed", {"event_type": "grant.connected"})   # a replay: the core's 409, counted written
    assert len(s.writer_log.facts) == 2


def test_a_core_that_refuses_active_keeps_no_key_and_no_event(flow):
    s, svc, core, keys, who = flow
    s.writer_log.fail = True
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    with pytest.raises(gr.Failed):
        s.complete(who, state, "the-code", "")
    assert not keys.has(GRANT) and s.writer_log.facts == []


def test_the_oldest_unfinished_sign_ins_of_a_person_go_first(flow):
    s, svc, core, keys, who = flow
    states = [_state(s.start(GRANT, who)["authorize_url"])["state"][0] for _ in range(si.MAX_STATES_PER_PERSON + 1)]
    assert [s.owns(x) for x in states] == [False] + [True] * si.MAX_STATES_PER_PERSON


@pytest.mark.parametrize("method,url", [
    ("GET", "https://oauth2.googleapis.com/token"), ("POST", "http://oauth2.googleapis.com/token"),
    ("POST", "https://oauth2.googleapis.com/tokeninfo"), ("POST", "https://oauth2.googleapis.com/token?x=1"),
    ("POST", "https://oauth2.googleapis.com:8443/token"), ("POST", "https://a@oauth2.googleapis.com/token"),
    ("POST", "https://evil.example/token")])
def test_the_client_of_a_sign_in_reaches_the_token_address_and_nothing_else(method, url):
    seen = []
    with token_client(httpx.MockTransport(lambda r: seen.append(r) or httpx.Response(200))) as http:
        with pytest.raises(gr.Refused, match="guard_refused"):
            http.request(method, url)
        assert seen == [] and http.post(TOKEN_URL).status_code == 200


def test_the_broker_writes_one_fact_as_itself(tmp_path):
    token, seen = tmp_path / "t", []
    token.write_text("core-token")
    fact = {"kind": "grant", "state": "active", "at": "2026-11-25T00:00:00Z"}

    def answer(request):
        seen.append((request.url.path, json.loads(request.content), request.headers["authorization"]))
        return httpx.Response(201, json={"id": 1})
    gr.CoreWriter("http://core.test", str(token), transport=httpx.MockTransport(answer)).add_fact(GRANT, fact, "broker:example-feed")
    assert seen == [("/v1/fact", {"node": GRANT, "body": fact, "source": "broker:example-feed"}, "Bearer core-token")]


def test_a_grant_written_by_another_person_writes_nothing(flow):
    s, svc, core, keys, who = flow
    core.add(GRANT, state=None, by=OTHER, person=OTHER)
    with pytest.raises(gr.Refused, match="grant_void"):
        s.start(GRANT, who)
    assert s.writer_log.facts == [] and svc.requests == []


@pytest.mark.parametrize("auth", ["none", "service"])
def test_a_sign_in_whose_key_call_an_install_changed_keeps_nothing_whatever_auth_says(flow, auth):
    """the image pin decides, not the body's auth; the id token goes to no unpinned call"""
    s, svc, core, keys, who = flow
    conn = copy.deepcopy(CONN)
    conn["auth"] = auth
    conn["calls"]["connect"]["keep"] = conn["calls"]["connect"]["keep"] + ["id_token"]
    s.connections.by["example-feed"] = conn
    state = _state(s.start(GRANT, who)["authorize_url"])["state"][0]
    with pytest.raises(gr.Refused, match="call_unpinned"):
        s.complete(who, state, "the-code", "")
    assert not keys.has(GRANT)
    assert all(r.url.host != "api.example.test" for r in svc.requests)


@pytest.mark.parametrize("kind", ["service", "public", "no calls"])
def test_a_sign_in_on_a_connection_whose_pin_is_not_a_persons_starts_nothing(flow, monkeypatch, kind):
    """a sign_in block an install puts on a service Connection sends nobody's id token there"""
    s, svc, core, keys, who = flow
    pin = {k: v for k, v in cx.PINS["example-feed"].items() if k != "calls"}
    if kind != "no calls":
        pin = {**cx.PINS["example-feed"], kind: {}}
    monkeypatch.setitem(cx.PINS, "example-feed", pin)
    with pytest.raises(gr.Refused, match="not_a_person_connection"):
        s.start(GRANT, who)
    assert svc.requests == []
