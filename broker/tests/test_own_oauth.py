"""A service a person connects with an OAuth app they registered themself (connect/own_app.py): the app's secret is kept and never said,
the consent is PKCE with a one-time `vxo_` state bound to the person, the grant is held to the provider's pinned ceiling, the token
is refreshed near expiry and a refused refresh asks for a reconnect, only declared GETs reach the one API host, and the grant is
revoked at the provider when it ends."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from vexa_broker.connect import own_key as ok, own_app as oo
from test_own_keys import ME, TEAM, YOU, Core, Service, service, world  # noqa: F401 — the own-keys world, reused

SECRET = "GOCSPX-made-up-client-secret-0123"
CLIENT = "123-made-up.apps.googleusercontent.com"
ACCESS, REFRESH = "ya29.made-up-access", "1//made-up-refresh"
READ = "https://www.googleapis.com/auth/gmail.readonly"
P = oo.PROVIDERS["gmail"]
REDIRECT = "https://brain.example.org/api/auth/callback/own"
RECORD = {"kind": "Connection", "provider": "gmail", "why": "So Claude can read your mail."}


class Google:
    """the token, revoke and Gmail endpoints, behind the own-keys Service's transport"""
    def __init__(self, s: Service):
        self.s, self.scope, self.refresh_answer, self.revoked, self.forms = s, READ, None, [], []
        s.answer = self.answer

    def answer(self, r: httpx.Request):
        host = r.headers["host"]
        if host == "oauth2.googleapis.com" and r.url.path == "/token":
            form = {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
            self.forms.append(form)
            if form["grant_type"] == "refresh_token" and self.refresh_answer is not None:
                return self.refresh_answer
            return httpx.Response(200, json={"access_token": ACCESS + str(len(self.forms)), "refresh_token": REFRESH,
                                             "expires_in": 3600, "token_type": "Bearer", "scope": self.scope})
        if host == "oauth2.googleapis.com" and r.url.path == "/revoke":
            self.revoked.append(parse_qs(r.content.decode())["token"][0])
            return httpx.Response(200)
        if host == "gmail.googleapis.com":
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        return httpx.Response(404)


@pytest.fixture
def g(world, service):
    world.own_keys.oauth._redirect = REDIRECT
    return Google(service)


def _view(world, rid, as_=ME):
    return world.http.post("/api/own/%s/view" % rid, headers={"x-as": as_}, json={"body": world.core_.records[rid][0]["body"]})


def _connect(world, rid, as_=ME, secret=SECRET, client=CLIENT, hash_=None):
    h = hash_ or _view(world, rid).json()["hash"]
    return world.http.post("/api/own/%s/connect" % rid, headers={"x-as": as_},
                           json={"client_id": client, "client_secret": secret, "group": None, "group_name": None, "hash": h})


def _callback(world, state, code="4/made-up-code", as_=ME, **kw):
    return world.http.post("/api/own/callback", headers={"x-as": as_}, json={"state": state, "code": code, **kw})


def _started(world, g):
    rid = world.core_.put(dict(RECORD))
    got = _connect(world, rid)
    assert got.status_code == 200, got.text
    return rid, parse_qs(urlsplit(got.json()["authorize_url"]).query)


def _connected(world, g):
    rid, q = _started(world, g)
    assert _callback(world, q["state"][0]).json()["status"] == "connected"
    return rid


def test_connect_answers_a_pkce_link_and_never_the_secret(world, g, caplog):
    caplog.set_level(logging.DEBUG)
    rid = world.core_.put(dict(RECORD))
    v = _view(world, rid).json()
    assert v["kind"] == "oauth" and v["authorize_base"] == P["authorize"] and v["redirect_uri"] == REDIRECT
    assert v["scopes"] == [READ] and v["host"] == "gmail.googleapis.com" and v["client"] is None and v["provider"] == "gmail"
    assert [c["path"] for c in v["calls"]] == ["/gmail/v1/users/me/messages", "/gmail/v1/users/me/messages/{id}"]
    got = _connect(world, rid, hash_=v["hash"])
    a = got.json()
    assert a["status"] == "authorize" and a["authorize_url"].startswith(P["authorize"] + "?") and a["title"] == "Gmail"
    q = parse_qs(urlsplit(a["authorize_url"]).query)
    assert q["state"][0].startswith("vxo_") and len(q["state"][0]) >= 4 + 43
    assert q["code_challenge_method"] == ["S256"] and len(q["code_challenge"][0]) == 43
    assert q["prompt"] == ["consent"] and q["redirect_uri"] == [REDIRECT] and q["client_id"] == [CLIENT] and q["scope"] == [READ]
    again = _view(world, rid).json()
    assert again["client"]["client_id"] == CLIENT and isinstance(again["client"]["at"], int)
    re_ = _connect(world, rid, secret="")                                  # a reconnect: the kept secret, no re-paste
    assert re_.json()["status"] == "authorize"
    assert _connect(world, rid, secret="", client="another.apps.googleusercontent.com").json()["reason"] == "client_secret"
    every = got.text + v.__repr__() + json.dumps(v) + json.dumps(again) + re_.text + caplog.text \
        + json.dumps(world.broker_.store.get(ok.INDEX).data)
    assert SECRET not in every
    assert g.s.seen == []                                                  # nothing left the broker before the consent


def test_connect_is_the_owners_and_bound_to_the_page(world, g):
    rid = world.core_.put(dict(RECORD))
    assert _connect(world, rid, as_=YOU, hash_="0" * 64).status_code == 404
    got = _connect(world, rid, hash_="0" * 64).json()
    assert got == {"status": "refused", "reason": "changed", "why": oo.WORDS["changed"]}
    bad = world.core_.put({**RECORD, "provider": "gmail-everything"})
    assert _view(world, bad).json()["reason"] == "unknown_provider"
    world.own_keys.oauth._redirect = ""
    assert _connect(world, rid).json()["reason"] == "not_configured"


def test_the_callback_keeps_the_grant(world, g, caplog):
    caplog.set_level(logging.DEBUG)
    rid, q = _started(world, g)
    got = _callback(world, q["state"][0])
    assert got.json() == {"status": "connected", "title": "Gmail", "rid": rid, "group": None}
    form = g.forms[-1]
    assert form["grant_type"] == "authorization_code" and form["redirect_uri"] == REDIRECT and form["client_secret"] == SECRET
    challenge = base64.urlsafe_b64encode(hashlib.sha256(form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == q["code_challenge"][0]
    d = world.broker_.store.get("own-" + rid).data
    assert d["state"] == "connected" and d["tokens"]["refresh_token"] == REFRESH and d["tokens"]["expires_at"] > time.time()
    assert SECRET not in got.text + caplog.text and REFRESH not in got.text + caplog.text


def test_the_callback_refuses(world, g, monkeypatch):
    rid, q = _started(world, g)
    assert _callback(world, "vxo_" + "x" * 43).json()["reason"] == "consent_state"           # never given
    assert _callback(world, "nope").json()["reason"] == "consent_state"
    assert _callback(world, q["state"][0], as_=YOU).json()["reason"] == "consent_state"      # another person: and spent
    assert _callback(world, q["state"][0]).json()["reason"] == "consent_state"               # used once
    _, q = _started(world, g)
    ok_ = _callback(world, q["state"][0])
    assert ok_.json()["status"] == "connected"
    assert _callback(world, q["state"][0]).json()["reason"] == "consent_state"               # reused after success
    _, q = _started(world, g)
    real = time.time
    monkeypatch.setattr(oo.time, "time", lambda: real() + oo.connect_seconds() + 1)
    assert _callback(world, q["state"][0]).json()["reason"] == "consent_state"               # expired
    monkeypatch.undo()
    _, q = _started(world, g)
    assert _callback(world, q["state"][0], code=None, error="access_denied").json()["reason"] == "consent_refused"
    assert len(g.forms) == 1                                                                # only the one good exchange


def test_a_scope_wider_than_the_ceiling_is_revoked_and_refused(world, g):
    g.scope = READ + " https://www.googleapis.com/auth/gmail.send"
    rid, q = _started(world, g)
    got = _callback(world, q["state"][0]).json()
    assert got["reason"] == "scope_wider" and got["why"] == oo.WORDS["scope_wider"]
    assert set(g.revoked) == {REFRESH, ACCESS + "1"}
    assert world.broker_.store.get("own-" + rid).data["tokens"] is None


def test_a_declared_call(world, g):
    rid = _connected(world, g)
    got = world.call(rid, "messages.list", {"q": "from:ann", "maxResults": 10})
    assert got.json() == {"status": "ok", "answer": {"messages": [{"id": "m1"}]}}
    r = g.s.seen[-1]
    assert r.method == "GET" and r.headers["host"] == "gmail.googleapis.com" and r.url.path == "/gmail/v1/users/me/messages"
    assert r.headers["authorization"] == "Bearer " + ACCESS + "1" and parse_qs(r.url.query.decode()) == {"q": ["from:ann"], "maxResults": ["10"]}
    assert world.call(rid, "messages.get", {"id": "m1", "format": "metadata"}).json()["status"] == "ok"
    assert g.s.seen[-1].url.path == "/gmail/v1/users/me/messages/m1"



def test_a_declared_call_with_the_pq_half(world, g):
    """an own-OAuth call crosses the same door: with VEXA_PQ_MODE accept and the core's ML-DSA key listed it needs Brain-Signature-PQ"""
    from conftest import PQ_KEY  # noqa: PLC0415
    rid = _connected(world, g)
    world.door_.pq_mode, world.door_.pq_keys = "accept", [PQ_KEY.public_key()]
    assert world.call(rid, "messages.list", {"q": "from:ann"}, pq=PQ_KEY).json()["status"] == "ok"
    assert world.call(rid, "messages.list", {"q": "from:ann"}).status_code == 401

@pytest.mark.parametrize("name,args,reason", [
    ("messages.send", {}, "unknown_call"), ("messages.delete", {"id": "m1"}, "unknown_call"),
    ("messages.list", {"maxResults": 51}, "bad_argument"), ("messages.list", {"host": "evil.example"}, "unknown_argument"),
    ("messages.get", {"id": "../../drafts"}, "bad_argument"), ("messages.get", {"id": "m1", "format": "raw"}, "bad_argument"),
    ("messages.list", {"pageToken": "a/b"}, "bad_argument"), ("messages.get", {}, "bad_argument"),
])
def test_an_undeclared_call_goes_nowhere(world, g, name, args, reason):
    rid = _connected(world, g)
    n = len(g.s.seen)
    got = world.call(rid, name, args).json()
    assert got == {"status": "refused", "reason": reason} and len(g.s.seen) == n


def test_an_inside_address_is_refused(world, g):
    rid = _connected(world, g)
    g.s.ip = "10.0.0.7"
    n = len(g.s.seen)
    assert world.call(rid, "messages.list", {}).json()["reason"] == "not_reachable" and len(g.s.seen) == n


def test_refresh_near_expiry(world, g):
    rid = _connected(world, g)
    rec = world.broker_.store.get("own-" + rid).data
    world.broker_.store.put("own-" + rid, {**rec, "tokens": {**rec["tokens"], "expires_at": time.time() + 120}})
    assert world.call(rid, "messages.list", {}).json()["status"] == "ok"
    assert g.forms[-1]["grant_type"] == "refresh_token" and g.forms[-1]["refresh_token"] == REFRESH
    assert g.s.seen[-1].headers["authorization"] == "Bearer " + ACCESS + "2"
    t = world.broker_.store.get("own-" + rid).data["tokens"]
    assert t["expires_at"] > time.time() + 3000 and t["refresh_token"] == REFRESH and t["scope"] == READ
    n = len(g.forms)
    assert world.call(rid, "messages.list", {}).json()["status"] == "ok" and len(g.forms) == n   # fresh: no refresh


def test_invalid_grant_asks_for_a_reconnect(world, g):
    rid = _connected(world, g)
    rec = world.broker_.store.get("own-" + rid).data
    world.broker_.store.put("own-" + rid, {**rec, "tokens": {**rec["tokens"], "expires_at": time.time() - 5}})
    g.refresh_answer = httpx.Response(400, json={"error": "invalid_grant"})
    n = len([r for r in g.s.seen if r.headers["host"] == "gmail.googleapis.com"])
    got = world.call(rid, "messages.list", {})
    assert got.json() == {"status": "refused", "reason": "needs_reconnect"}
    assert world.broker_.store.get("own-" + rid).data["state"] == "needs_reconnect"
    forms = len(g.forms)
    assert world.call(rid, "messages.list", {}).json()["reason"] == "needs_reconnect" and len(g.forms) == forms
    assert len([r for r in g.s.seen if r.headers["host"] == "gmail.googleapis.com"]) == n          # nothing was sent


def test_another_group_needs_no_way_to_the_service(world, g):
    rid = _connected(world, g)
    asked = {"client_id": CLIENT, "client_secret": "", "group": TEAM, "group_name": "Team", "hash": _view(world, rid).json()["hash"]}
    def press(): return world.http.post("/api/own/%s/connect" % rid, headers={"x-as": ME}, json=asked).json()["status"]
    assert _view(world, rid).json()["kept"] == {"group": None}
    assert (press(), _view(world, rid).json()["kept"]) == ("connected", {"group": TEAM})
    assert press() == "authorize"                            # nothing new: they want to sign in once more


def test_disconnect_revokes_and_deletes(world, g):
    rid = _connected(world, g)
    assert world.http.post("/api/own/%s/disconnect" % rid, headers={"x-as": YOU}).status_code == 404
    got = world.http.post("/api/own/%s/disconnect" % rid, headers={"x-as": ME})
    assert got.json() == {"status": "disconnected", "rid": rid}
    assert set(g.revoked) == {REFRESH, ACCESS + "1"}
    assert world.broker_.store.get("own-" + rid) is None and rid not in world.broker_.store.get(ok.INDEX).data["c"]
    assert world.call(rid, "messages.list", {}).status_code == 404


def test_a_failed_revoke_still_deletes(world, g):
    rid = _connected(world, g)
    inner = g.answer
    g.s.answer = lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")) if r.url.path == "/revoke" else inner(r)
    assert world.http.post("/api/own/%s/disconnect" % rid, headers={"x-as": ME}).json()["status"] == "disconnected"
    assert world.broker_.store.get("own-" + rid) is None


def test_the_follower_ends_it_with_its_record(world, g):
    gone, revoked = _connected(world, g), _connected(world, g)
    assert world.broker_.store.get("own-" + gone) is None                  # the second took the first's place (same host)
    assert len(g.revoked) == 2
    pending = world.core_.put(dict(RECORD))
    _connect(world, pending)                                               # a kept app, never consented
    world.core_.records[revoked][1].append({"by": ME, "body": {"kind": "grant", "state": "revoked"}})
    del world.core_.records[pending]
    assert world.own_keys.tick() == 2
    assert world.broker_.store.get("own-" + revoked) is None and world.broker_.store.get("own-" + pending) is None
    assert len(g.revoked) == 4


def test_a_key_record_says_its_kind(world, service):
    from test_own_keys import body
    rid = world.core_.put(body())
    assert _view(world, rid).json()["kind"] == "key"


def test_the_pin_file_holds(tmp_path):
    good = json.loads(oo.FILE.read_text())
    for bad in ({"token": "http://oauth2.googleapis.com/token"}, {"revoke": "https://oauth2.googleapis.com/revoke?x=1"},
                {"host": "localhost"}, {"calls": {"messages.send": {"method": "GET", "path": "/v1/send", "reads": "x", "args": {}}}},
                {"calls": {"messages.list": {"method": "POST", "path": "/v1/m", "reads": "x", "args": {}}}},
                {"params": {"redirect_uri": "https://evil.example/"}}):
        d = json.loads(json.dumps(good))
        d["providers"]["gmail"].update(bad)
        f = tmp_path / "p.json"
        f.write_text(json.dumps(d))
        with pytest.raises(ValueError):
            oo.load(f)


def test_in_the_app(client):
    assert client.post("/api/own/callback", json={}).status_code == 401
    assert client.post("/api/own/%s/disconnect" % uuid.uuid4(), json={}).status_code == 401


@pytest.mark.parametrize("extra", [{"client_id": CLIENT}, {"client_secret": SECRET}, {"authorize": "https://evil.example/auth"},
                                   {"host": "evil.example"}, {"service": "Gmail"}])
def test_the_record_holds_no_app_nor_endpoint(world, g, extra):
    rid = world.core_.put({**RECORD, **extra})
    assert _view(world, rid).status_code == 404
    assert _connect(world, rid, hash_="0" * 64).status_code == 404 and g.s.seen == []


# ---- google-calendar and zoom: the same flow, read-only -----------------------------------------------------------------------
CAL_READ = "https://www.googleapis.com/auth/calendar.readonly"
ZOOM_READ = ["meeting:read:list_meetings", "meeting:read:meeting", "cloud_recording:read:list_user_recordings",
             "cloud_recording:read:list_recording_files"]


def test_calendar_and_zoom_load_read_only():
    cal, zoom = oo.PROVIDERS["google-calendar"], oo.PROVIDERS["zoom"]
    assert cal["host"] == "www.googleapis.com" and cal["scopes"] == [CAL_READ]
    assert set(cal["calls"]) == {"calendarlist.list", "events.list", "events.get"}
    assert zoom["host"] == "api.zoom.us" and zoom["scopes"] == ZOOM_READ
    assert (zoom["authorize"], zoom["token"], zoom["revoke"]) == (
        "https://zoom.us/oauth/authorize", "https://zoom.us/oauth/token", "https://zoom.us/oauth/revoke")
    assert {c["path"] for c in zoom["calls"].values()} == {
        "/v2/users/me/meetings", "/v2/meetings/{meetingId}", "/v2/users/me/recordings", "/v2/meetings/{meetingId}/recordings"}
    for p in (cal, zoom):
        assert all(c["method"] == "GET" for c in p["calls"].values())
        for c in p["calls"].values():                               # every arg bounded, every string one patterned
            for r in c["args"].values():
                assert "enum" in r or ("max" in r and (r["type"] == "int" or "pattern" in r))


@pytest.mark.parametrize("provider,call", [("google-calendar", "events.list"), ("zoom", "meetings.list")])
def test_a_post_call_is_refused_at_load(tmp_path, provider, call):
    d = json.loads(oo.FILE.read_text())
    d["providers"][provider]["calls"][call]["method"] = "POST"
    f = tmp_path / "p.json"
    f.write_text(json.dumps(d))
    with pytest.raises(ValueError, match=provider):
        oo.load(f)


@pytest.mark.parametrize("provider,name,args", [
    ("google-calendar", "events.watch", {"calendarId": "primary"}), ("google-calendar", "channels.stop", {}),
    ("google-calendar", "events.get", {"calendarId": "primary", "eventId": "../x"}),
    ("google-calendar", "events.list", {"calendarId": "primary", "sendUpdates": "all"}),
    ("zoom", "meetings.delete", {"meetingId": "1"}), ("zoom", "recordings.get", {"meetingId": "a/b"}),
    ("zoom", "recordings.list", {"from": "yesterday"}),
])
def test_calendar_and_zoom_refuse_what_is_not_declared(provider, name, args):
    with pytest.raises(oo.Refused):
        oo.declared_url(oo.PROVIDERS[provider], name, args)


def test_calendar_and_zoom_declared_urls():
    url, q = oo.declared_url(oo.PROVIDERS["google-calendar"], "events.list",
                             {"calendarId": "a@group.calendar.google.com", "updatedMin": "2026-12-01T00:00:00Z", "singleEvents": "true"})
    assert url == "https://www.googleapis.com/calendar/v3/calendars/a%40group.calendar.google.com/events"
    assert q == [("updatedMin", "2026-12-01T00:00:00Z"), ("singleEvents", "true")]
    url, q = oo.declared_url(oo.PROVIDERS["zoom"], "recordings.list", {"from": "2026-12-01", "to": "2026-12-12"})
    assert url == "https://api.zoom.us/v2/users/me/recordings" and q == [("from", "2026-12-01"), ("to", "2026-12-12")]
    assert oo.declared_url(oo.PROVIDERS["zoom"], "meetings.get", {"meetingId": "85746065432"})[0] == \
        "https://api.zoom.us/v2/meetings/85746065432"


class Zoom:
    """zoom.us token and revoke, and api.zoom.us, behind the own-keys Service's transport"""
    def __init__(self, s: Service):
        self.s, self.scope, self.revoked, self.forms, self.auth = s, " ".join(ZOOM_READ), [], [], []
        s.answer = self.answer

    def answer(self, r: httpx.Request):
        host = r.headers["host"]
        if host == "zoom.us" and r.url.path in ("/oauth/token", "/oauth/revoke"):
            self.auth.append(r.headers.get("authorization"))
        if host == "zoom.us" and r.url.path == "/oauth/token":
            self.forms.append({k: v[0] for k, v in parse_qs(r.content.decode()).items()})
            return httpx.Response(200, json={"access_token": "zoom-made-up-access", "refresh_token": "zoom-made-up-refresh",
                                             "expires_in": 3600, "token_type": "bearer", "scope": self.scope})
        if host == "zoom.us" and r.url.path == "/oauth/revoke":
            self.revoked.append(parse_qs(r.content.decode())["token"][0])
            return httpx.Response(200)
        if host == "api.zoom.us":
            return httpx.Response(200, json={"meetings": [{"id": 1}]})
        return httpx.Response(404)


@pytest.fixture
def z(world, service):
    world.own_keys.oauth._redirect = REDIRECT
    return Zoom(service)


ZOOM_CLIENT = "made-up-zoom-client"
ZOOM_BASIC = "Basic " + base64.b64encode((ZOOM_CLIENT + ":" + SECRET).encode()).decode()


def _zoom_started(world):
    rid = world.core_.put({"kind": "Connection", "provider": "zoom", "why": "So Claude can read your meetings."})
    got = _connect(world, rid, client=ZOOM_CLIENT)
    assert got.status_code == 200 and got.json()["status"] == "authorize", got.text
    q = parse_qs(urlsplit(got.json()["authorize_url"]).query)
    assert q["scope"] == [" ".join(ZOOM_READ)] and got.json()["authorize_url"].startswith("https://zoom.us/oauth/authorize?")
    return rid, q


def test_zoom_connects_and_reads(world, z, caplog):
    caplog.set_level(logging.DEBUG)
    rid, q = _zoom_started(world)
    got = _callback(world, q["state"][0])
    assert got.json()["status"] == "connected"
    form = z.forms[-1]                                       # client_auth basic: the app in the Basic header, never in the form
    assert z.auth == [ZOOM_BASIC] and "client_secret" not in form and "client_id" not in form
    assert form["grant_type"] == "authorization_code" and form["code_verifier"] and q["code_challenge_method"] == ["S256"]
    assert SECRET not in got.text + caplog.text
    rec = world.broker_.store.get("own-" + rid).data
    world.broker_.store.put("own-" + rid, {**rec, "tokens": {**rec["tokens"], "expires_at": time.time() + 60}})
    assert world.call(rid, "meetings.list", {}).json()["status"] == "ok"
    assert z.forms[-1]["grant_type"] == "refresh_token" and "client_secret" not in z.forms[-1] and z.auth[-1] == ZOOM_BASIC
    assert world.call(rid, "meetings.list", {"type": "upcoming", "page_size": 30}).json() == {"status": "ok", "answer": {"meetings": [{"id": 1}]}}
    r = z.s.seen[-1]
    assert r.method == "GET" and r.headers["host"] == "api.zoom.us" and r.url.path == "/v2/users/me/meetings"
    n = len(z.s.seen)
    assert world.call(rid, "meetings.delete", {"meetingId": "1"}).json()["reason"] == "unknown_call" and len(z.s.seen) == n


def test_zoom_scope_wider_than_the_ceiling_is_refused(world, z):
    z.scope = " ".join(ZOOM_READ) + " meeting:write:meeting"
    rid, q = _zoom_started(world)
    got = _callback(world, q["state"][0]).json()
    assert got["reason"] == "scope_wider" and got["why"] == oo.WORDS["scope_wider"]
    assert set(z.revoked) == {"zoom-made-up-refresh", "zoom-made-up-access"}
    assert z.auth == [ZOOM_BASIC] * 3                                     # the exchange and both revokes
    assert world.broker_.store.get("own-" + rid).data["tokens"] is None


def test_zoom_disconnect_revokes_with_basic(world, z):
    rid, q = _zoom_started(world)
    assert _callback(world, q["state"][0]).json()["status"] == "connected"
    assert world.http.post("/api/own/%s/disconnect" % rid, headers={"x-as": ME}).json()["status"] == "disconnected"
    assert set(z.revoked) == {"zoom-made-up-refresh", "zoom-made-up-access"} and z.auth[-2:] == [ZOOM_BASIC] * 2


def test_gmail_keeps_the_body_and_an_unknown_client_auth_is_refused(world, g, tmp_path):
    assert P["client_auth"] == "body"
    rid, q = _started(world, g)
    _callback(world, q["state"][0])
    assert g.forms[-1]["client_secret"] == SECRET
    d = json.loads(oo.FILE.read_text())
    d["providers"]["zoom"]["client_auth"] = "header"
    f = tmp_path / "p.json"
    f.write_text(json.dumps(d))
    with pytest.raises(ValueError, match="client_auth"):
        oo.load(f)


def test_calendar_scope_wider_than_the_ceiling_is_refused(world, g):
    g.scope = CAL_READ + " https://www.googleapis.com/auth/calendar.events"
    rid = world.core_.put({"kind": "Connection", "provider": "google-calendar", "why": "So Claude can read your calendar."})
    q = parse_qs(urlsplit(_connect(world, rid).json()["authorize_url"]).query)
    assert q["scope"] == [CAL_READ]
    got = _callback(world, q["state"][0]).json()
    assert got["reason"] == "scope_wider"
    assert world.broker_.store.get("own-" + rid).data["tokens"] is None
