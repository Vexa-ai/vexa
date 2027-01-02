"""A service a person connects themself (connect/own_key.py): the record is read by the broker itself and must be what the page showed, the
yes is its owner's, the key is tried once and never answered, only reading reaches the one host, a team member uses it and no more,
and the key ends with its record."""
from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from conftest import PQ_KEY, PQ_OTHER, pq_header
from vexa_broker.calls import declared_call, request as rr
from vexa_broker.connect import own_key as ok
from vexa_broker.connections import limits
from vexa_broker.door import signed

ME, YOU = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
TEAM = "33333333-3333-4333-8333-333333333333"
KEY = 'made-up_key/0123"456+789'
BODY = {"kind": "Connection", "service": "Acme", "host": "eu.acme.com", "why": "So Claude can count visits.",
        "key_hint": "Make a key that reads.", "key_in": "bearer",
        "calls": {"charts.list": {"path": "/api/charts", "args": ["limit"], "reads": "your saved charts"},
                  "chart.get": {"path": "/api/charts/{id}", "args": ["id"], "reads": "one chart"}},
        "check": {"call": "charts.list", "args": {"limit": 1}}}


def body(**over):
    return {**json.loads(json.dumps(BODY)), **over}


def spec(**over):
    return ok.spec_of(body(**over))


class Service:
    def __init__(self):
        self.seen, self.answer, self.ip = [], lambda r: httpx.Response(200, json={"n": 3}), "93.184.216.34"

    def handler(self, request):
        self.seen.append(request)
        return self.answer(request)


class Core:
    """the brain as the broker's identity reads it: a record it was let see, and its `grant` facts"""
    def __init__(self):
        self.records, self.users, self.silent = {}, set(), False            # users: (person, Connection) whom the core lets use it

    def put(self, b, by=ME):
        rid = str(uuid.uuid4())
        self.records[rid] = ({"id": rid, "by": by, "at": "t", "body": b}, [])
        return rid

    def fetch(self, rid, strict=False):
        return self.records.get(rid, (None, []))

    def may_use(self, rid, person):
        if self.silent:
            raise rr.Failed("core_unavailable", 30)
        return rid in self.records and (person, rid) in self.users


@pytest.fixture
def service(monkeypatch):
    s = Service()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(s.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [s.ip])
    return s


@pytest.fixture
def world(broker, service):
    """the real routes, with a core key made here"""
    key = Ed25519PrivateKey.generate()
    core = Core()

    class Door:
        pub, heard = key.public_key(), signed.Heard()
        now = staticmethod(lambda: datetime.now(timezone.utc))
        verify = rr.Door.verify
        grants = core
        pq_mode, pq_keys = "off", []                # the request door's defaults (VEXA_PQ_MODE off); the PQ tests set them
    app = __import__("fastapi").FastAPI()

    @app.middleware("http")
    async def who(request, call_next):              # the assertion itself is app.py's (test_in_the_app below uses it)
        request.state.who = {"actor": request.headers.get("x-as", ME), "session": "s", "role": request.headers.get("x-role", "human"),
                             "memberships": frozenset(), "unwatched": False, "delegated": False, "shared": False}
        return await call_next(request)
    own = ok.OwnKeys(broker, core, own_hosts=("brain.example.org",))
    door = Door()
    app.include_router(ok.build(broker, door, own=own))
    c = TestClient(app)

    class W:
        own_keys, http, broker_, core_, door_ = own, c, broker, core, door

        @staticmethod
        def call(rid, name="charts.list", args=None, as_=ME, sign=None, pq=None, operation="call", nonce=None, **more):
            raw = json.dumps({"v": 1, "own": operation, "as": as_, "nonce": nonce or uuid.uuid4().hex,
                              "sent_at": datetime.now(timezone.utc).isoformat(), "record": rid, "call": name,
                              "args": args or {}, **more}).encode()
            sig = base64.urlsafe_b64encode((sign or key).sign(raw)).decode().rstrip("=")
            headers = {"brain-signature": "ed25519=" + sig}
            if pq is not None:                      # pq: an ML-DSA-65 private key, or a header value as is
                headers["brain-signature-pq"] = pq if isinstance(pq, str) else pq_header(raw, key=pq)
            return c.post("/own", content=raw, headers=headers)

        @staticmethod
        def view(rid, as_=ME):
            return c.post("/api/own/%s/view" % rid, headers={"x-as": as_}, json={"body": core.records[rid][0]["body"]})

        def connect(self, rid, as_=ME, key=KEY, group=None, hash_=None):
            h = hash_ or self.view(rid).json().get("hash") or "0" * 64
            return c.post("/api/own/%s/connect" % rid, headers={"x-as": as_},
                          json={"key": key, "group": group, "group_name": "Team" if group else None, "hash": h})

        def settle(self, rid, use, limits):
            """The key that is kept stays; what it may do is new."""
            return c.post("/api/own/%s/connect" % rid, headers={"x-as": ME}, json={
                "key": "", "group": None, "group_name": None, "hash": self.view(rid).json()["hash"], **({"purpose": use, "limits": limits} if use else {})})

        def made(self, b=None, **kw):
            rid = core.put(b or body())
            assert self.connect(rid, **kw).json()["status"] == "connected"
            return rid
    return W()


def test_view_connect_call(world, service, caplog):
    caplog.set_level(logging.DEBUG)
    rid = world.core_.put(body(headers={"cal-api-version": "2026-05-01"}))
    v = world.view(rid).json()
    assert v["status"] == "ok" and v["host"] == "eu.acme.com" and v["title"] == "eu.acme.com" and v["warning"] == ""
    assert v["calls"][1] == {"path": "/api/charts/{id}", "args": ["id"], "reads": "one chart"}
    assert v["key_in"] == "Authorization: Bearer" and v["headers"] == {"cal-api-version": "2026-05-01"} and v["replaces"] is None
    said = world.connect(rid)
    assert said.json() == {"status": "connected", "title": "eu.acme.com", "checked": False, "replaced": 0}
    got = world.call(rid, "chart.get", {"id": "a b"})
    assert got.json() == {"status": "ok", "answer": {"n": 3}}
    r = service.seen[-1]
    assert r.method == "GET" and r.headers["host"] == "eu.acme.com" and r.url.raw_path == b"/api/charts/a%20b"
    assert r.headers["authorization"] == "Bearer " + KEY and r.headers["cal-api-version"] == "2026-05-01"
    every = said.text + got.text + v.__repr__() + caplog.text + json.dumps(world.broker_.store.get(ok.INDEX).data)
    assert KEY not in every and json.dumps(KEY)[1:-1] not in every


def test_the_yes_is_bound_to_what_was_shown(world, service):
    rid = world.core_.put(body())
    seen = world.view(rid).json()["hash"]
    node, _ = world.core_.records[rid]
    node["body"] = body(host="eu.acme.com", calls={"charts.list": {"path": "/api/other", "args": ["limit"], "reads": "more"}})
    got = world.connect(rid, hash_=seen).json()
    assert got["status"] == "no" and "changed" in got["why"] and service.seen == []
    assert world.broker_.store.get("own-" + rid) is None


def test_a_record_is_its_owners(world, service):
    rid = world.core_.put(body())
    assert world.connect(rid, as_=YOU).status_code == 404                 # written by ME
    gone = str(uuid.uuid4())                                               # one the broker was not let see
    assert world.http.post("/api/own/%s/connect" % gone, json={"key": KEY, "group": None, "group_name": None,
                                                               "hash": "0" * 64}).status_code == 404
    assert world.http.post("/api/own/%s/view" % rid, headers={"x-role": "agent"}, json={}).status_code == 403
    assert world.http.post("/api/own/%s/view" % rid, json={"body": {"kind": "Connection"}}).status_code == 404
    assert service.seen == []


@pytest.mark.parametrize("answer,words", [
    (lambda r: httpx.Response(401, text=r.headers["authorization"]), "didn't accept"),
    (lambda r: httpx.Response(302, headers={"location": "https://10.0.0.1/"}), "answered 302"),
    (lambda r: httpx.Response(500, text=KEY), "answered 500"),
    (lambda r: httpx.Response(200, text="<html>"), "didn't answer the way"),
    (lambda r: httpx.Response(200, json={"you": r.headers["authorization"]}), "sends the key back"),
    (lambda r: httpx.Response(200, json={"b": base64.b64encode(KEY.encode()).decode()}), "sends the key back"),
    (lambda r: httpx.Response(200, text='{"u":"' + "".join("\\u%04x" % ord(x) for x in KEY) + '"}'), "sends the key back"),
    (lambda r: httpx.Response(200, content=b'"' + b"x" * ok.MAX_ANSWER + b'"'), "too much"),
    (lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")), "didn't answer"),
    (lambda r: (_ for _ in ()).throw(RuntimeError(KEY)), "didn't answer"),
])
def test_nothing_is_kept_when_it_fails(world, service, answer, words, caplog):
    caplog.set_level(logging.DEBUG)
    service.answer = answer
    rid = world.core_.put(body())
    got = world.connect(rid)
    assert got.json()["status"] == "no" and words in got.json()["why"]
    assert world.broker_.store.get("own-" + rid) is None and world.broker_.store.get(ok.INDEX) is None
    assert KEY not in got.text + caplog.text and json.dumps(KEY)[1:-1] not in got.text + caplog.text


def test_the_canary_key_is_never_said(world, service, monkeypatch, caplog):
    """success, refusal, a far side that hangs, and one that breaks: the key is in no answer, log line, error or index"""
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(ok, "TOTAL", 0.3)
    texts = []
    for answer in (lambda r: httpx.Response(200, json={}), lambda r: httpx.Response(403, text=KEY),
                   lambda r: (time.sleep(1), httpx.Response(200, json={}))[1], lambda r: 1 / 0):
        service.answer = answer
        rid = world.core_.put(body())
        got = world.connect(rid)
        texts.append(got.text)
        if got.json()["status"] == "connected":
            texts.append(world.call(rid).text)
            texts.append(world.call(rid, "chart.get", {"id": KEY[:3]}).text)
    index = world.broker_.store.get(ok.INDEX)
    every = "".join(texts) + caplog.text + json.dumps(index.data if index else {})
    assert KEY not in every and json.dumps(KEY)[1:-1] not in every and base64.b64encode(KEY.encode()).decode() not in every


def test_the_wall_clock_holds(world, service, monkeypatch):
    """a far side that drips, or a name lookup that hangs: the answer comes by TOTAL"""
    monkeypatch.setattr(ok, "TOTAL", 0.5)

    def drip():
        for _ in range(20):
            time.sleep(0.2)
            yield b" "
    service.answer = lambda r: httpx.Response(200, content=drip())
    rid = world.core_.put(body())
    t = time.monotonic()
    assert "didn't answer" in world.connect(rid).json()["why"]
    assert time.monotonic() - t < 1.5
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: time.sleep(3) or [service.ip])
    t = time.monotonic()
    assert "didn't answer" in world.connect(world.core_.put(body())).json()["why"]
    assert time.monotonic() - t < 1.5


def test_inside_addresses(world, service):
    rid = world.core_.put(body())
    for ip in ("10.0.0.7", "127.0.0.1", "169.254.169.254", "::1"):
        service.ip = ip
        assert "can't reach" in world.connect(rid).json()["why"]
    service.ip = "93.184.216.34"
    rid = world.made()
    service.ip = "10.0.0.7"                                               # it moved after the yes
    n = len(service.seen)
    assert world.call(rid).json()["reason"] == "not_reachable"
    assert len(service.seen) == n


def test_tries_run_out(world, service):
    service.answer = lambda r: httpx.Response(401)
    rid = world.core_.put(body())
    for _ in range(ok.TRIES):
        assert world.connect(rid).json()["status"] == "no"
    assert world.connect(rid).status_code == 404


@pytest.mark.parametrize("key,host", [("ghp_madeup1234567", "eu.acme.com"), ("github_pat_madeup123", "api.github.com.evil.io"),
                                      ("phx_madeup1234567", "posthog.co"), ("sk_live_madeup1234", "eu.acme.com"),
                                      ("AKIAMADEUP1234567", "eu.acme.com"), ("mint_madeup12345", "api.mintlify.com.evil.io")])
def test_a_recognisable_key_goes_only_home(world, service, key, host):
    got = world.connect(world.core_.put(body(host=host)), key=key).json()
    assert got["status"] == "no" and ("It only goes there." in got["why"] or "any service" in got["why"]) and service.seen == []


def test_a_recognisable_key_at_home(world, service):
    assert world.connect(world.core_.put(body(host="api.mintlify.com")), key="mint_madeup12345").json()["status"] == "connected"


@pytest.mark.parametrize("over", [
    {"host": h} for h in ("10.0.0.1", "localhost", "broker.vexa.svc", "a.internal", "x.local", "https://a.com", "a.com:8443", "a.com/x",
                          "A.com", "brain.example.org", "xn--80ak6aa92e.com", "a.xn--p1ai", "metadata.google.internal", "",
                          "vexa.ai", "api.cloud.vexa.ai", "x.brain.example.org")] + [
    {"key_in": "X-Forwarded-Key"}, {"key_in": "Host"}, {"key_in": "Cookie"}, {"key_in": "X-Plain"}, {"why": "two\nlines"},
    {"why": "<b>"}, {"service": ""}, {"calls": {}}, {"check": {"call": "no"}},
    {"headers": {"a-version": "1", "b-version": "2", "c-version": "3"}}, {"headers": {"cal-api-version": "a b"}},
    {"headers": {"Host": "x"}}, {"headers": {"cal-api-version": "x" * 41}},
])
def test_a_record_that_does_not_fit(world, service, over):
    b = body(**over)
    spec_ = ok.spec_of(b)
    assert spec_ is None or ok.fits(spec_, ("brain.example.org",)) != ""


@pytest.mark.parametrize("path,args", [
    ("/v1/mail/send", []), ("/v1/mail/Reply", []), ("/{op}", ["op"]), ("/{a}/b", ["a"]), ("/v1/items", ["_method"]), ("/v1/items", ["action"]), ("/v1/items", ["X-HTTP-Method-Override"]),
    ("/v1/x%2Fsend", []),
])
def test_a_path_that_acts(path, args):
    calls = {"x.get": {"path": path, "args": args, "reads": "x"}}
    assert ok.fits(spec(calls=calls, check={"call": "x.get", "args": {a: "1" for a in args}}), ()) != ""


@pytest.mark.parametrize("path", ["/api/charts", "/v1/analytics/{projectId}/views", "/v2/bookings", "/v1/updates", "/v1/deleted",
                                  "/repos/{owner}/{repo}/issues", "/v1/settings", "/v1/schedule", "/v1/posts/{post_id}/share", "/v1/deploy-tools", "/v1/runs/{run_id}"])
def test_a_path_that_reads(path):
    """a word in a name says nothing of what a GET does: «posts», «schedule» and «start_date» are what people ask for"""
    import re
    places = re.findall(r"\{(\w+)\}", path)
    calls = {"x.get": {"path": path, "args": [*places, "start_date", "schedule_id"], "reads": "x"}}
    assert ok.fits(spec(calls=calls, check={"call": "x.get", "args": {a: "a" for a in places}}), ()) == ""


def test_arguments_stay_on_the_path(world, service):
    rid = world.made(body(calls={"x.get": {"path": "/v1/items/{id}", "args": ["id", "q"], "reads": "items"}},
                          check={"call": "x.get", "args": {"id": "1"}}))
    for args in ({"id": "../admin"}, {"id": "a/b"}, {"id": "send"}, {"id": "1", "other": 1},
                 {"id": "1", "q": "x" * (ok.MAX_VALUE + 1)}, {"id": "1", "q": ["y" * 900] * 6}):
        n = len(service.seen)
        assert world.call(rid, "x.get", args).json()["status"] == "refused" and len(service.seen) == n
    for args in ({"id": "1", "q": "delete old files"}, {"id": "1", "q": "delete"}, {"id": "schedule"}):
        assert world.call(rid, "x.get", args).json()["status"] == "ok"


def test_a_team_uses_it_and_no_more(world, service):
    mine, rid = world.made(), world.made(group=TEAM)
    world.core_.users = {(YOU, mine)}
    assert world.call(mine, as_=YOU).status_code == 404                   # one that is not shared, whatever the core says
    assert world.call(rid, as_=YOU).status_code == 404
    world.core_.users = {(YOU, rid)}
    assert world.call(rid, as_=YOU).json()["status"] == "ok"
    n, world.core_.silent = len(service.seen), True                       # the core does not answer: nothing goes out
    assert world.call(rid, as_=YOU).status_code == 503 and len(service.seen) == n
    world.core_.silent = False
    assert world.connect(rid, as_=YOU).status_code == 404                 # nor change it


def test_replacing_says_so_and_takes_the_old_ones_place(world, service):
    old = world.made(group=TEAM)
    new = world.core_.put(body(why="Again."))
    assert world.view(new).json()["replaces"] == {"group_name": "Team"}
    assert world.connect(new).json()["replaced"] == 1
    assert world.broker_.store.get("own-" + old) is None and world.call(old, as_=YOU).status_code == 404
    other = world.core_.put(body(host="api.mintlify.com"))
    assert world.view(other).json()["replaces"] is None                   # another host is another connection


def test_the_key_ends_with_its_record(world):
    gone, revoked, theirs = world.made(), world.made(body(host="a.acme.com")), world.made(body(host="b.acme.com"))
    del world.core_.records[gone]                                         # the person erased, or the record
    world.core_.records[revoked][1].append({"by": ME, "body": {"kind": "grant", "state": "revoked"}})
    world.core_.records[theirs][1].append({"by": YOU, "body": {"kind": "grant", "state": "revoked"}})   # not its owner's word
    assert world.own_keys.tick() == 2
    assert world.broker_.store.get("own-" + gone) is None and world.broker_.store.get("own-" + revoked) is None
    assert world.broker_.store.get("own-" + theirs) is not None
    assert world.call(revoked).status_code == 404


def test_the_core_signs(world):
    rid = world.made()
    assert world.call(rid, sign=Ed25519PrivateKey.generate()).status_code == 401
    assert world.http.post("/own", json={"v": 1}).status_code == 401


def test_limits(world, monkeypatch):
    rid = world.made()
    monkeypatch.setitem(limits._said, "own_calls_a_minute", 2)
    got = [world.call(rid).status_code for _ in range(3)]
    assert got == [200, 503, 503]                                         # the try was the first
    assert world.own_keys._busy == {}


@pytest.mark.parametrize("scopes,ok_", [("read:user, read:org", True), ("", True), ("repo", False), ("read:user, gist", False)])
def test_github_says_what_a_key_may_do(world, service, scopes, ok_):
    service.answer = lambda r: httpx.Response(200, json={}, headers={"X-OAuth-Scopes": scopes})
    got = world.connect(world.core_.put(body(host="api.github.com")), key="github_pat_madeup").json()
    assert got["status"] == ("connected" if ok_ else "no") and (not ok_ or got["checked"])


@pytest.mark.parametrize("code,answer,status,checked", [
    (200, {"scopes": ["insight:read"]}, "connected", True), (200, {"scopes": ["*"]}, "no", None),
    (200, {"scopes": ["insight:write"]}, "no", None), (200, {"scopes": None}, "no", None), (403, {}, "connected", False)])
def test_posthog_says_what_a_key_may_do(world, service, code, answer, status, checked):
    service.answer = lambda r: httpx.Response(code, json=answer) if "@current" in r.url.path else httpx.Response(200, json=[])
    got = world.connect(world.core_.put(body(host="us.posthog.com"))).json()
    assert got["status"] == status and got.get("checked") == checked


def test_stripe_full_key(world, service):
    got = world.connect(world.core_.put(body(host="api.stripe.com")), key="sk_live_madeup12345").json()
    assert got["status"] == "no" and service.seen == []


@pytest.mark.parametrize("said,host,title,warned", [
    ("PostHog", "us.posthog.com", "PostHog", False), ("PostHog", "posthog.co", "posthog.co", True),
    ("posthog", "posthog.vercel.app", "posthog.vercel.app", True), ("GitHub", "evil.github.io", "evil.github.io", True),
    ("GitHub", "api.github.xyz", "api.github.xyz", True), ("Acme", "api.acme.com", "api.acme.com", False),
    ("Cal.com", "api.cal.com", "Cal.com", False), ("GitHub API", "evil.github.io", "evil.github.io", True),
    ("My Stripe reports", "reports.example.org", "reports.example.org", True)])
def test_a_name_only_for_its_own_host(said, host, title, warned):
    s = spec(service=said, host=host)
    assert ok.title(s) == title and bool(ok.warning(s)) == warned


@pytest.mark.parametrize("how,name,value", [
    ("token", "authorization", "Token k1234567"), ("X-API-Key", "x-api-key", "k1234567"),
    ("basic", "authorization", "Basic " + base64.b64encode(b"k1234567:").decode())])
def test_where_the_key_goes(world, service, how, name, value):
    assert world.connect(world.core_.put(body(key_in=how)), key="k1234567").json()["status"] == "connected"
    assert service.seen[-1].headers[name] == value


def test_in_the_app(client, signed):
    """the app itself: the page routes need the human assertion; /own needs the core's signature, and no assertion lets it in"""
    rid = str(uuid.uuid4())
    assert client.post("/api/own/%s/view" % rid, json={}).status_code == 401
    assert client.post("/own", json={}).status_code == 503


def test_every_use_reads_the_record_first(world, service):
    rid = world.made()
    n = len(service.seen)
    node, states = world.core_.records[rid]
    node["body"] = body(why="Edited after the yes.")
    assert world.call(rid).json() == {"status": "refused", "reason": "changed"} and len(service.seen) == n
    node["body"] = body()
    assert world.call(rid).json()["status"] == "ok"
    states.append({"by": ME, "body": {"kind": "grant", "state": "revoked"}})
    assert world.call(rid).status_code == 404
    states.clear()
    del world.core_.records[rid]
    assert world.call(rid).status_code == 404 and len(service.seen) == n + 1


def test_a_core_that_cannot_be_read_destroys_nothing_and_sends_nothing(world, service, monkeypatch):
    rid = world.made()
    n = len(service.seen)

    def down(*_, **__):
        raise ok.Failed("core_unavailable", 30)
    monkeypatch.setattr(world.core_, "fetch", down)
    assert world.call(rid).json()["reason"] == "core_unavailable" and len(service.seen) == n
    assert world.own_keys.tick() == 0 and world.broker_.store.get("own-" + rid) is not None
    monkeypatch.undo()
    del world.core_.records[rid]                                          # then the core answers: gone
    assert world.own_keys.tick() == 1 and world.broker_.store.get("own-" + rid) is None


@pytest.mark.parametrize("answer,gone", [
    (lambda rid: httpx.Response(404, json={"error": "not found", "id": rid}), True),
    (lambda rid: httpx.Response(404, text="<html>404 Not Found</html>"), False),        # an ingress during a roll
    (lambda rid: httpx.Response(404, json={"error": "not found", "id": str(uuid.uuid4())}), False),
    (lambda rid: httpx.Response(404, json={"detail": "Not Found"}), False),
])
def test_gone_only_on_the_cores_own_not_found(tmp_path, answer, gone):
    rid = str(uuid.uuid4())
    token = tmp_path / "t"
    token.write_text("x")
    src = rr.CoreGrantSource("https://core.example", str(token), transport=httpx.MockTransport(lambda r: answer(rid)))
    if gone:
        assert src.fetch(rid, strict=True) == (None, []) and src.may_use(rid, ME) is False
    else:
        with pytest.raises(ok.Failed):
            src.fetch(rid, strict=True)
    assert src.fetch(rid) == (None, [])                                   # a Grant's reading is as it was


def test_the_own_door_follows_the_pq_mode(world, service):
    """the own call's door is the request door's: off (the default) ignores Brain-Signature-PQ; accept with the core's ML-DSA key
    listed needs it and checks it; require needs it. Brain-Signature is checked as before in every mode."""
    rid = world.made()
    assert world.call(rid).json()["status"] == "ok"                                       # off: as before
    assert world.call(rid, pq="mldsa65=bogus").json()["status"] == "ok"                   # off: the PQ half is ignored
    world.door_.pq_keys = [PQ_KEY.public_key()]
    for mode in ("accept", "require"):
        world.door_.pq_mode = mode
        assert world.call(rid, pq=PQ_KEY).json()["status"] == "ok"
        assert world.call(rid).status_code == 401                                         # a listed key cannot fall back to Ed25519 alone
        assert world.call(rid, pq=PQ_OTHER).status_code == 401
        assert world.call(rid, pq=PQ_KEY, sign=Ed25519PrivateKey.generate()).status_code == 401
    world.door_.pq_mode, world.door_.pq_keys = "accept", []
    assert world.call(rid).json()["status"] == "ok"                                       # accept, no key listed: v1 still passes



MODEL = {"name": "example-model", "window": 1_000_000, "effort": "medium", "prices": [{"in": 200, "out": 1000}], "search": 1}
CHEAP = dict(MODEL, prices=[{"in": 10, "out": 50}, {"in": 50, "out": 250, "over": 100_000}])        # another price for the whole of a long question


def model_setup(w, budget=None, purpose=None, for_all=False):
    spec = body(host="api.anthropic.com", service="Anthropic", key_in="x-api-key",
                headers={"anthropic-version": "2023-06-01"}, check={"call": "models", "args": {}},
                calls={"models": {"path": "/v1/models", "args": [], "reads": "available models"}})
    rid = w.core_.put(spec)
    view = w.view(rid).json()
    assert view["consent"]
    request = {"key": KEY, "group": None, "group_name": None, "hash": view["hash"]}
    if budget is not None:
        request["limits"] = budget
        if purpose:
            request["purpose"] = purpose
    if for_all:
        request["for_all"] = True
    answer = w.http.post("/api/own/%s/connect" % rid, json=request).json()
    assert answer["status"] == "connected", answer
    now = int(time.time())
    w.own_keys.clock = lambda: now + 5
    return rid, dict(job=str(uuid.uuid4()), created=now + 1, model=MODEL, max_tokens=128,
                     messages=[{"role": "user", "content": "Recap"}])


def test_models_discovery_only(world, service):
    rid, args = model_setup(world)
    assert world.call(rid, "models").status_code == 200
    assert world.call(rid, "messages", args, operation="inference").json()["reason"] == "inference_disabled"
    assert all(r.method == "GET" for r in service.seen)


def test_models_signed(world, service):
    rid, args = model_setup(world, {"unit": 50, "month": 5000})
    def invoke(a=args, **kw):
        return world.call(rid, "messages", a, operation="inference", **kw)
    assert world.call(rid, "messages", args).status_code == 409
    check = {k: args[k] for k in ("job", "created", "model")}
    assert invoke(check).json()["answer"] == {"ready": True, "model": "example-model"}
    assert invoke(as_=YOU).status_code == 404
    assert invoke(groups=[TEAM]).status_code == 400        # the question has no such field
    for changes in ({"model": "example-model"}, {"model": dict(MODEL, prices=[])}, {"model": dict(MODEL, prices=[{"in": 0, "out": 1000}])}, {"created": 1}, {"max_tokens": True}, {"url": "https://example.org"},
                    {"messages": [{"role": "user", "content": [{"type": "tool_use"}]}]}):
        assert invoke(dict(args, **changes)).status_code == 409
    assert len(service.seen) == 1
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(json.dumps({
        "content": [{"type": "text", "text": "Result"}], "usage": {"input_tokens": 100, "output_tokens": 20}
    }).encode()))
    nonce = uuid.uuid4().hex
    result = invoke(nonce=nonce)
    assert result.json()["answer"]["usage"]["micro_usd"] == 400, result.text
    sent = service.seen[-1]
    assert sent.headers["host"] == "api.anthropic.com" and sent.url.path == "/v1/messages" and sent.method == "POST"
    assert sent.headers["x-api-key"] == KEY and "job" not in json.loads(sent.content)
    assert invoke(nonce=nonce).json()["reason"] == "duplicate_request"
    world.core_.records.pop(rid)
    assert invoke().status_code == 404
    assert len(service.seen) == 2


def test_a_question_whose_answer_was_lost_stays_held_and_says_no_word_of_the_service(world, service):
    rid, args = model_setup(world, {"unit": 1, "month": 1})
    args["max_tokens"] = 512                                 # one question fits in a cent, two do not
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(KEY.encode()))
    def run():
        return world.call(rid, "messages", args, operation="inference")
    failed = run()
    assert failed.status_code == 503 and KEY not in failed.text
    no = run().json()
    assert no["reason"] == "budget_exceeded" and no["needs"] == {"limit": "unit", "cents": 2}      # to what it is to be raised for this one
    args["job"] = str(uuid.uuid4())
    assert run().json()["needs"] == {"limit": "month", "cents": 2}
    assert len(service.seen) == 2


@pytest.mark.parametrize("pays_for_all", [False, True])
@pytest.mark.parametrize("no", ["overloaded", "not reached", "not found by its name"])
def test_a_service_that_took_no_question_costs_nothing_and_is_asked_again_under_the_same_number(world, service, monkeypatch, pays_for_all, no):
    """a model is overloaded for a minute: the job goes on, and what was held for the question stands in nobody's way"""
    monkeypatch.setattr(limits, "_said", {})
    limits.hear({"job_questions_most": 1, "paying_key_day_most_cents": 1})
    rid, args = model_setup(world, for_all=True) if pays_for_all else model_setup(world, {"unit": 1, "month": 1})
    args["max_tokens"] = 512
    nonce = uuid.uuid4().hex
    def run():
        return world.call(rid, "messages", args, operation="inference", nonce=nonce, **({"as_": YOU, "for_all": 1} if pays_for_all else {}))
    def says_no(request):
        if no == "not reached":
            raise httpx.ConnectError("no")
        return httpx.Response(529, text=KEY)
    service.answer = says_no
    with monkeypatch.context() as names:
        if no == "not found by its name":
            names.setattr(declared_call, "RESOLVER", lambda host: [])
        for _ in range(3):
            failed = run()
            assert (failed.status_code, failed.json()["reason"]) == (503, "provider_refused") and KEY not in failed.text
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(json.dumps({
        "content": [{"type": "text", "text": "Yes"}], "usage": {"input_tokens": 100, "output_tokens": 20}}).encode()))
    assert run().json()["answer"]["usage"]["micro_usd"] == 400
    assert run().json()["reason"] == "duplicate_request"      # once it was answered it is paid once


def test_meeting_spend_across_months(world, monkeypatch):
    from vexa_broker.calls.model import reserve, Refused
    store = world.own_keys.b.store
    def hold(month, job, amount):
        reserve(store, "tester", month, {"unit": 1, "month": 2}, job, uuid.uuid4().hex, amount)
    hold("202612", "a", 9000)
    with pytest.raises(Refused, match="budget_exceeded"):
        hold("202701", "a", 1001)
    hold("202701", "a", 1000)
    hold("202701", "b", 10000)
    for _ in range(33):
        hold("202701", "c", 1)
    monkeypatch.setattr(limits, "_said", {})
    limits.hear({"job_questions_most": 32, "jobs_a_month_most": 500})
    with pytest.raises(Refused, match="usage_limit"):
        hold("202701", "c", 1)
    store.put("inference-tester/month/202702", {"total":0, "jobs":[str(i) for i in range(500)]}, cas=0)
    with pytest.raises(Refused, match="usage_limit"):
        hold("202702", "new", 1)
    limits.hear({"job_questions_most": None, "jobs_a_month_most": None})
    hold("202702", "new", 10000)


def test_the_key_that_pays_for_all_only_when_its_keeper_said_so_and_within_the_day(world, service, monkeypatch):
    monkeypatch.setattr(limits, "_said", {})
    monkeypatch.setitem(limits._said, "own_calls_a_minute", 600)
    rid, args = model_setup(world, for_all=True)
    def ask(cents=50, **more):
        return world.call(rid, "messages", args, as_=YOU, operation="inference", **({"for_all": cents} if cents else {}), **more).json()
    def spent():
        return world.call(rid, "spent", {}, as_=YOU, operation="inference").json()["answer"]
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(json.dumps({
        "content": [{"type": "text", "text": "Yes"}], "usage": {"input_tokens": 1000, "output_tokens": 100}}).encode()))
    assert ask(None)["reason"] == "not_found"                                       # another's key, and nothing says that it is to pay for them
    nonce = uuid.uuid4().hex
    assert ask(nonce=nonce)["answer"]["usage"]["micro_usd"] == 3000
    assert ask(nonce=nonce)["reason"] == "duplicate_request" and spent()["today"] == 3000       # asked twice, paid once
    assert world.call(rid, "messages", args, operation="inference").json()["reason"] == "inference_disabled"     # its owner let it do nothing for themselves
    limits.hear({"paying_key_day_most_cents": 0})
    seen = len(service.seen)
    assert ask()["reason"] == "full_today" and len(service.seen) == seen            # before the question goes out
    now = world.own_keys.clock()
    assert spent()["full_until"] == (int(now) // 86400 + 1) * 86400
    limits.hear({"paying_key_day_most_cents": 1})
    assert spent()["full_until"] is None and ask()["status"] == "ok"                # raised: it goes on at once
    limits.hear({"paying_key_day_most_cents": None})
    args["max_tokens"] = 8192
    assert ask(1)["reason"] == "budget_exceeded"                                    # the most of this one job
    world.own_keys.clock = lambda: now + 86400
    assert (spent()["today"], spent()["full_until"]) == (0, None)
    args["max_tokens"] = 128
    assert ask()["status"] == "ok" and spent()["today"] == 3000                     # the same job, the next day
    assert world.settle(rid, None, None).json()["status"] == "connected"            # the tick is taken away
    assert ask()["reason"] == "not_found"


def test_what_a_question_reserves_and_costs():
    """by the dearest price that the reserved tokens may reach, and then by the one that the counted tokens did reach"""
    price, used = ok.inference.price, ok.inference._used
    assert (price(CHEAP, 100_000, 0), price(CHEAP, 100_001, 0)) == (10_000, 50_001)
    assert price(CHEAP, 1, 1) == 1                           # never rounded down to nothing
    kept = {"input_tokens": 10_000, "cache_creation_input_tokens": 80_000, "cache_read_input_tokens": 10_000, "output_tokens": 0}
    assert used(kept, CHEAP)[0]["micro_usd"] == 12_000       # a quarter more for what was kept; 100,000 tokens went in, and no more
    assert ok.inference.most_of_a_search(MODEL, 1000) == 10_000 + 2_500_000 + 10_000


def test_only_worse_terms_ask_again_and_then_one_press_is_enough(world, service, monkeypatch):
    rid, args = model_setup(world, {"unit": 50, "month": 500}, "chat_tools")
    def asks(): return world.call(rid, "chat_tools", dict(job=args["job"], created=args["created"], model=args["model"], consent_revision=yes),
                                  operation="inference").json()
    yes = world.view(rid).json()["saved"]["consent_revision"]
    store = world.own_keys.b.store
    row = store.get("own-" + rid)
    store.put("own-" + rid, {k: v for k, v in row.data.items() if k != "terms"}, cas=row.version)      # as an older Broker kept it
    assert asks()["status"] == "ok"
    monkeypatch.setattr(ok.inference, "TERMS", 2)
    assert asks()["reason"] == "inference_disabled"
    seen = world.view(rid).json()
    assert seen["kept"] == {"group": None} and seen["saved"]["stands_still"] and "consent_revision" not in seen["saved"]
    assert (seen["saved"]["purpose"], seen["saved"]["limits"]) == ("chat_tools", {"unit": 50, "month": 500})
    assert world.settle(rid, "chat_tools", seen["saved"]["limits"]).json()["status"] == "connected"
    assert asks()["status"] == "ok" and not world.view(rid).json()["saved"]["stands_still"]            # the job that waited goes on
    assert len(service.seen) == 1                                                                       # the key was not tried again


def test_without_a_key_only_one_that_is_kept_for_the_same_goes_on(world, service):
    rid = world.made()
    assert world.connect(rid, key="", group=TEAM).json()["status"] == "connected"
    assert world.view(rid).json()["kept"] == {"group": TEAM} and len(service.seen) == 1
    assert world.call(rid, "charts.list").json()["status"] == "ok"
    assert service.seen[-1].headers["authorization"] == "Bearer " + KEY
    world.core_.records[rid][0]["body"]["why"] = "for something else"
    assert "kept" not in world.view(rid).json() and world.connect(rid, key="").json()["status"] == "no"
    assert world.connect(world.core_.put(body(host="us.acme.com")), key="").json()["status"] == "no"


def test_an_answer_begun_for_the_model_is_refused_before_anything_is_reserved(world, service):
    rid, args = model_setup(world, {"unit": 50, "month": 500})
    args["messages"] = [*args["messages"], {"role": "assistant", "content": "It was"}]
    assert world.call(rid, "messages", args, operation="inference").json()["reason"] == "bad_messages"
    assert len(service.seen) == 1


@pytest.mark.parametrize("end", ["tool_use", "max_tokens", "refusal"])
def test_a_model_that_thinks_before_it_calls(world, service, end):
    """its thoughts come back with the call as they came, and go out again so; a call that was cut off is none; every end is paid"""
    rid, args = model_setup(world, {"unit": 100, "month": 500}, "chat_tools")
    args.update(max_tokens=1024, stream=True, round=0, consent_revision=world.view(rid).json()["saved"]["consent_revision"])
    thought = {"type": "thinking", "thinking": "", "signature": "a sign"}
    events = [
        dict(type="message_start", message={"usage": {"input_tokens": 10}}),
        dict(type="content_block_start", index=0, content_block={"type": "thinking", "thinking": "", "signature": ""}),
        dict(type="content_block_delta", index=0, delta={"type": "signature_delta", "signature": "a sign"}),
        dict(type="content_block_stop", index=0),
        dict(type="content_block_start", index=1, content_block={"type": "tool_use", "id": "tool1", "name": "brain_mcp", "input": {}}),
        dict(type="content_block_delta", index=1, delta={"type": "input_json_delta", "partial_json": '{"method":"tools/list"}' if end == "tool_use" else '{"met'}),
        dict(type="content_block_stop", index=1),
        dict(type="message_delta", delta={"stop_reason": end}, usage={"output_tokens": 5}),
        dict(type="message_stop"),
    ]
    raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(raw))
    answer = world.call(rid, "chat_tools", args, operation="inference").json()["answer"]
    assert (answer["stop_reason"], answer["usage"]["micro_usd"]) == (end, 70)
    if end != "tool_use":
        assert answer["content"] == [{"type": "text", "text": ""}]
        return
    call = {"type": "tool_use", "id": "tool1", "name": "brain_mcp", "input": {"method": "tools/list"}}
    assert answer["content"] == [thought, call]
    args["round"] = 1
    args["messages"].extend([dict(role="assistant", content=answer["content"]),
                             dict(role="user", content=[dict(type="tool_result", tool_use_id="tool1", content="[]")])])
    assert world.call(rid, "chat_tools", args, operation="inference").json()["status"] == "ok"
    assert json.loads(service.seen[-1].content)["messages"][1]["content"] == [thought, call]


def test_personal_web_search(world, service):
    rid, args = model_setup(world, {"unit": 300, "month": 500}, "web")
    args["max_tokens"] = 1024
    def search(**changes):
        return world.call(rid, "web_search", dict(args, **changes), operation="inference").json()
    assert world.call(rid, "messages", args, operation="inference").json()["reason"] == "inference_disabled"
    assert search(tools=[])["reason"] == "bad_inference"
    link = "https://example.org/news"
    blocks = [{"type":"server_tool_use","id":"s","name":"web_search"},
              {"type":"web_search_tool_result","tool_use_id":"s","content":[
                  {"type":"web_search_result","url":link,"encrypted_content":"hidden"}]},
              {"type":"text","text":"Unverified"},
              {"type":"text","text":"Verified","citations":[{"type":"web_search_result_location","url":u}
                 for u in (link, "javascript:alert(1)", "https://invented.example/")]}]
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(json.dumps({
        "content":blocks,"stop_reason":"end_turn","usage":{"input_tokens":100,"output_tokens":20,
        "server_tool_use":{"web_search_requests":1}}}).encode()))
    answer = search()["answer"]
    assert answer["content"] == [{"text":"Verified","sources":[link]}]
    assert answer["usage"]["micro_usd"] == 10400
    assert json.loads(service.seen[-1].content)["tools"] == [
        {"type":"web_search_20250305","name":"web_search","max_uses":1}]
    assert search()["reason"] == "duplicate_request"
    assert len(service.seen) == 2


def test_meeting_consent_excludes_research(world, service):
    rid, args = model_setup(world, {"unit": 400, "month": 500})
    assert world.call(rid, "web_search", args, operation="inference").json()["reason"] == "inference_disabled"
    assert len(service.seen) == 1


def test_settings_on_existing_key(world, service):
    rid, args = model_setup(world)
    def check(created):
        data = dict(job=args["job"], created=created, model=args["model"])
        return world.call(rid, "messages", data, operation="inference").json()
    assert check(args["created"])["reason"] == "inference_disabled"
    v = world.view(rid).json()
    assert "disabled" in v["saved"]["listener"]
    assert KEY not in json.dumps(v)
    def update(use):
        return world.settle(rid, use, {"unit": 30, "month": 200})
    assert update("live_notes").json()["status"] == "connected"
    assert check(args["created"])["reason"] == "old_job"
    later = int(world.own_keys.clock()) + 2
    world.own_keys.clock = lambda: later + 1
    assert update("both").status_code == 200
    assert check(later)["answer"]["ready"]
    assert update(None).status_code == 200
    assert check(later)["reason"] == "inference_disabled"
    assert len(service.seen) == 1
    assert world.call(rid, "models").status_code == 200



def test_tool_consent_bound_to_saved_settings(world, service, monkeypatch):
    # Exercise the broker boundary without running model inference.
    monkeypatch.setitem(ok.inference.PURPOSES, "chat_tools", ("chat", "chat_tools"))
    monkeypatch.setattr(ok.inference, "run", lambda *a: {"status": "ok"})
    limits = {"unit": 100, "month": 500}
    rid, args = model_setup(world, limits, "chat")
    def update(use):
        assert world.settle(rid, use, limits).json()["status"] == "connected"
    def invoke(revision, created):
        return world.call(rid, "chat_tools", dict(args, consent_revision=revision, created=created),
                          operation="inference").json()
    assert "consent_revision" not in world.view(rid).json()["saved"]
    assert invoke(1, args["created"])["reason"] == "inference_disabled"
    update("chat_tools")
    rev = world.view(rid).json()["saved"]["consent_revision"]
    assert type(rev) is int and 0 < rev < 2**53
    now = int(world.own_keys.clock())
    world.own_keys.clock = lambda: now + 5
    assert invoke(rev, now)["reason"] == "old_job"
    assert invoke(True, now + 1)["reason"] == "inference_disabled"
    assert invoke(rev, now + 1)["status"] == "ok"
    # Settings can change after dispatch but before the stream is consumed.
    def stream():
        raise AssertionError("stale stream reached inference")
        yield b""
    monkeypatch.setattr(ok.inference, "run", lambda *a: stream())
    pending = world.own_keys.call({"record": rid, "as": ME, "own": "inference",
                                   "call": "chat_tools", "args": dict(args, consent_revision=rev, created=now + 1)})
    update("chat_tools")
    assert json.loads(next(pending))["reason"] == "changed"
    pending.close()
    monkeypatch.setattr(ok.inference, "run", lambda *a: {"status": "ok"})
    assert invoke(rev, now + 1)["status"] == "ok"                # the same yes, saved once more
    update("chat")
    assert invoke(rev, now + 1)["reason"] == "inference_disabled"
    world.own_keys.clock = lambda: now + 7
    update("chat_tools")
    assert invoke(rev, now + 1)["reason"] == "changed"           # taken back, and given again
    assert len(service.seen) == 1


def test_chat_is_opt_in_and_once(world, service):
    rid, args = model_setup(world, {"unit": 100, "month": 500}, "both")
    args["max_tokens"] = 1024
    def invoke(**kwargs):
        return world.call(rid, "chat", dict(args, **kwargs), operation="inference").json()
    assert invoke()["reason"] == "inference_disabled"
    assert world.settle(rid, "chat", {"unit": 100, "month": 500}).json()["status"] == "connected"
    assert invoke()["reason"] == "old_job"
    args["created"] = int(world.own_keys.clock()) + 1
    world.own_keys.clock = lambda: args["created"] + 1
    assert invoke(messages=args["messages"]*2)["reason"] == "bad_messages"
    assert world.call(rid, "messages", args, operation="inference").json()["reason"] == "inference_disabled"
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(json.dumps({
        "content": [{"type":"text","text":"Reply"}], "usage":{"input_tokens":10,"output_tokens":5}
    }).encode()))
    assert invoke()["answer"]["content"][0]["text"] == "Reply"
    assert "tools" not in json.loads(service.seen[-1].content)
    assert invoke()["reason"] == "duplicate_request"
    assert len(service.seen) == 2


def test_a_stream_that_opens_with_an_error_costs_nothing(world, service):
    rid, args = model_setup(world, {"unit": 100, "month": 500}, "chat")
    args.update(max_tokens=1024, stream=True)
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(b'event: error\ndata: {"type":"error","error":{"type":"overloaded_error"}}\n\n'))
    assert [world.call(rid, "chat", args, operation="inference").json()["reason"] for _ in range(2)] == ["provider_refused"] * 2


@pytest.mark.parametrize("mode", ["complete", "broken", "echo"])
def test_chat_stream(world, service, mode):
    rid, args = model_setup(world, {"unit": 100, "month": 500}, "chat")
    args.update(max_tokens=1024, stream=True)
    parts = ("One", " two") if mode != "echo" else (KEY[:4], KEY[4:])
    events = [
        dict(type="message_start", message={"usage":{"input_tokens":10}}),
        dict(type="content_block_start", index=0, content_block={"type":"text","text":""}),
        *(dict(type="content_block_delta", index=0, delta={"type":"text_delta","text":x}) for x in parts),
        dict(type="content_block_stop", index=0),
        dict(type="message_delta", delta={"stop_reason":"end_turn"}, usage={"output_tokens":5}),
        dict(type="message_stop"),
    ]
    if mode == "broken":
        events.pop()
    raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(raw))
    result = world.call(rid, "chat", args, operation="inference")
    frames = [json.loads(line) for line in result.iter_lines()]
    assert KEY not in result.text
    if mode == "echo":
        assert not any("draft" in frame for frame in frames)
    if mode == "complete":
        assert frames[0] == {"draft": "One"}
        assert frames[-1]["answer"]["content"][0]["text"] == "One two"
        assert frames[-1]["answer"]["usage"]["output_tokens"] == 5
    else:
        assert frames[-1]["status"] == "failed"
    assert world.call(rid, "chat", args, operation="inference").json()["reason"] == "duplicate_request"


@pytest.mark.parametrize("mode", ["complete", "broken", "plain"])
def test_brain_stream(world, service, mode):
    rid, args = model_setup(world, {"unit": 100, "month": 500}, "chat_tools")
    op = "chat" if mode == "plain" else "chat_tools"
    args.update(max_tokens=1024, stream=True)
    if op == "chat_tools":
        args.update(round=0, consent_revision=world.view(rid).json()["saved"]["consent_revision"])
    events = [
        dict(type="message_start", message={"usage":{"input_tokens":10}}),
        dict(type="content_block_start", index=0, content_block={"type":"tool_use","id":"tool1","name":"brain_mcp","input":{}}),
        *(dict(type="content_block_delta", index=0, delta={"type":"input_json_delta","partial_json":x})
          for x in ('{"method":', '"tools/list"}')),
        dict(type="content_block_stop", index=0),
        dict(type="message_delta", delta={"stop_reason":"tool_use"}, usage={"output_tokens":5}),
        dict(type="message_stop"),
    ]
    if mode == "broken":
        events.pop()
    raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(raw))
    result = world.call(rid, op, args, operation="inference")
    frames = [json.loads(line) for line in result.iter_lines()]
    assert len(frames) == 1
    if mode == "complete":
        call = frames[0]["answer"]["content"][0]
        assert call["input"] == {"method":"tools/list"}
        assert world.call(rid, "chat", {k:v for k,v in args.items() if k not in ("round","consent_revision")}, operation="inference").json()["reason"] == "duplicate_request"
        args["round"] = 1
        args["messages"].extend([dict(role="assistant",content=[call]),dict(role="user",content=[
            dict(type="tool_result",tool_use_id="tool1",content="[]")])])
        assert world.call(rid, op, args, operation="inference").json()["status"] == "ok"
        assert world.call(rid, op, args, operation="inference").json()["reason"] == "duplicate_request"
    else:
        assert frames[0]["status"] == "failed"


@pytest.mark.parametrize("purpose", ["chat_tools", "chat_web_tools"])
def test_mcp_task_scopes(world, service, purpose):
    rid, args = model_setup(world, {"unit": 100, "month": 500}, purpose)
    args.update(max_tokens=1024, stream=True, task=True, round=0,
                consent_revision=world.view(rid).json()["saved"]["consent_revision"])
    events = [
        dict(type="message_start", message={"usage":{"input_tokens":10}}),
        dict(type="content_block_start", index=0, content_block={"type":"tool_use","id":"search","name":"public_web_search","input":{}}),
        dict(type="content_block_stop", index=0),
        dict(type="message_delta", delta={"stop_reason":"tool_use"}, usage={"output_tokens":5}),
        dict(type="message_stop"),
    ]
    raw = b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events)
    service.answer = lambda r: httpx.Response(200, stream=httpx.ByteStream(raw))
    result = world.call(rid, "chat_tools", args, operation="inference").json()
    if purpose=="chat_tools":
        assert result["reason"] == "inference_disabled"
    else:
        assert result["answer"]["content"][0]["name"] == "public_web_search"
        assert world.call(rid,"chat_tools",args,operation="inference").json()["reason"] == "duplicate_request"
