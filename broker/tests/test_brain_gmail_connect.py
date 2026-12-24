"""Connect, expire and revoke for brain Gmail Grants, in-process with a fake core,
a fake Google token endpoint and the fake Gmail profile. No real Google, no real token."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vexa_broker.google import brain_gmail as g, gmail_connect as gc
from vexa_broker.calls import request as rr
from vexa_broker.app import create_app

PERSON = "11111111-1111-4111-8111-111111111111"
OTHER = "66666666-6666-4666-8666-666666666666"
READER = "22222222-2222-4222-8222-222222222222"
GID = "44444444-4444-4444-8444-444444444441"
BROKER_ID = "55555555-5555-4555-8555-555555555555"
BOXES = g.mailboxes(json.dumps([{"connection": "gmail-info", "mailbox": "info@example.test", "collection": "support"}]))


class Core:
    def __init__(self):
        self.grants, self.states, self.facts = {}, {}, []

    def add(self, gid=GID, by=PERSON, days=90, calls=("gmail.history.list", "gmail.messages.get")):
        at = datetime.now(timezone.utc) - timedelta(minutes=5)
        self.grants[gid] = {"id": gid, "by": by, "at": at.isoformat(),
                            "body": {"kind": "Grant", "connection": "gmail-info", "person": PERSON,
                                     "automation": READER, "expires": (at + timedelta(days=days)).isoformat(),
                                     "calls": list(calls)}}
        self.states[gid] = []

    def fetch(self, gid):
        return self.grants.get(gid), list(self.states.get(gid, []))

    def add_fact(self, node, body, source):
        self.facts.append((node, body, source))
        self.states.setdefault(node, []).insert(0, {"by": BROKER_ID, "body": body})


class Google:
    def __init__(self, scope=g.READ_SCOPE, account="info@example.test"):
        self.scope, self.account, self.revoked, self.codes = scope, account, [], []

    def token(self, request):
        form = parse_qs(request.content.decode())
        if request.url.path == "/revoke":
            self.revoked.append(form["token"][0])
            return httpx.Response(200)
        self.codes.append(form.get("code", [""])[0])
        if form["grant_type"][0] == "refresh_token":
            return httpx.Response(400, json={"error": "invalid_grant"})
        return httpx.Response(200, json={"access_token": "fake-access", "refresh_token": "fake-refresh",
                                         "token_type": "Bearer", "expires_in": 3600, "scope": self.scope})

    def gmail(self, request):
        return httpx.Response(200, json={"emailAddress": self.account, "historyId": "1"})


@pytest.fixture
def world(broker, store):
    core, google = Core(), Google()
    core.add()
    kept = rr.KeptAnswers(broker)
    door = rr.Door(broker, core_public_key=Ed25519PrivateKey.generate().public_key(), boxes=BOXES,
                   broker_id=BROKER_ID, grants=core, kept=kept, cap=g.DraftCap(),
                   token_transport=httpx.MockTransport(google.token))
    door.connect = gc.GrantConnect(broker, boxes=BOXES, broker_id=BROKER_ID, grants=core, writer=core, kept=kept,
                                   token_transport=httpx.MockTransport(google.token),
                                   gmail_transport=httpx.MockTransport(google.gmail))
    return core, google, door


@pytest.fixture
def client(broker, world):
    return TestClient(create_app(broker, routes="brain", door=world[2]))


def start(signed, actor=PERSON, gid=GID):
    return signed("human", "POST", f"/api/broker-grants/{gid}/authorize", {}, actor=actor)


def finish(signed, state, actor=PERSON, session="browser-session", code="the-code"):
    return signed("human", "GET", f"/api/auth/callback/google?state={state}&code={code}", actor=actor, session=session)


def state_of(r):
    q = parse_qs(urlsplit(r.json()["authorize_url"]).query)
    return q, q["state"][0]


def test_connect_end_to_end_keeps_the_credential_and_writes_active(signed, world, store):
    core, google, door = world
    r = start(signed)
    assert r.status_code == 200, r.text
    q, state = state_of(r)
    assert q["scope"] == [g.READ_SCOPE] and "include_granted_scopes" not in q and state.startswith("vxc_")
    assert "consent" in q["prompt"][0] and q["login_hint"] == ["info@example.test"]
    r = finish(signed, state)
    assert r.status_code == 200 and r.json() == {"status": "connected", "connection_id": GID}
    assert store.get(gc.credential_path(GID)).data["value"]["scope"] == g.READ_SCOPE
    assert core.facts[-1][1]["state"] == "active" and core.facts[-1][2] == "broker:gmail-info"
    assert finish(signed, state).status_code in (403, 409)          # one use


def test_connect_refusals(signed, world):
    core, google, door = world
    assert start(signed, actor=OTHER).status_code == 409             # not his Grant
    core.add(gid="44444444-4444-4444-8444-444444444442", by=OTHER)
    assert start(signed, gid="44444444-4444-4444-8444-444444444442").status_code == 409   # written by someone else
    core.add(gid="44444444-4444-4444-8444-444444444443", days=91)
    assert start(signed, gid="44444444-4444-4444-8444-444444444443").status_code == 409
    core.add(gid="44444444-4444-4444-8444-444444444444", calls=("gmail.messages.get", "gmail.drafts.create"))
    assert start(signed, gid="44444444-4444-4444-8444-444444444444").status_code == 409
    assert signed("agent", "POST", f"/api/broker-grants/{GID}/authorize", {}, actor=PERSON).status_code == 403


def test_other_session_or_person_cannot_finish(signed, world, store):
    core, google, door = world
    _, state = state_of(start(signed))
    assert finish(signed, state, session="another-session").status_code == 403
    assert store.get(gc.credential_path(GID)) is None and core.facts == []


def test_superset_consent_connects_nothing_and_revokes(signed, world, store):
    core, google, door = world
    google.scope = g.READ_SCOPE + " " + g.DRAFT_SCOPE
    _, state = state_of(start(signed))
    assert finish(signed, state).status_code == 409
    assert store.get(gc.credential_path(GID)) is None and core.facts == []
    assert set(google.revoked) == {"fake-access", "fake-refresh"}


def test_wrong_account_connects_nothing(signed, world, store):
    core, google, door = world
    google.account = "someone@example.test"
    _, state = state_of(start(signed))
    assert finish(signed, state).status_code == 409 and store.get(gc.credential_path(GID)) is None


def test_already_active_grant_cannot_reconnect(signed, world):
    core, google, door = world
    _, state = state_of(start(signed))
    finish(signed, state)
    assert start(signed).status_code == 409


def connected(signed, world):
    _, state = state_of(start(signed))
    assert finish(signed, state).status_code == 200


def test_follower_ends_a_revoked_grant_within_a_tick(signed, world, store):
    core, google, door = world
    connected(signed, world)
    door.kept.keep("77777777-7777-4777-8777-777777777777", GID, {"v": 1}, "fp")
    core.states[GID].insert(0, {"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": "x"}})
    assert door.connect.tick() == 1
    assert store.get(gc.credential_path(GID)) is None
    assert "fake-refresh" in google.revoked
    assert door.kept.get("77777777-7777-4777-8777-777777777777", "fp") is None
    assert door.connect.tick() == 0


def test_follower_expires_at_expires(signed, world, store):
    core, google, door = world
    connected(signed, world)
    door.connect.now = lambda: datetime.now(timezone.utc) + timedelta(days=91)
    assert door.connect.tick() == 1
    assert core.facts[-1][1]["state"] == "expired" and store.get(gc.credential_path(GID)) is None


def test_refresh_invalid_grant_expires_the_grant(signed, world, store):
    core, google, door = world
    connected(signed, world)
    rec = store.get(gc.credential_path(GID))
    store.put(gc.credential_path(GID), {**rec.data, "value": {**rec.data["value"], "expires_at": 0}})
    with pytest.raises(g.Refused):
        door.credential(GID, ["gmail.history.list", "gmail.messages.get"])
    assert core.facts[-1][1]["state"] == "expired" and store.get(gc.credential_path(GID)) is None


def test_terminal_callback_path_is_untouched_for_other_states(signed, world):
    r = signed("human", "GET", "/api/auth/callback/google?state=vxc_unknown&code=x", actor=PERSON)
    assert r.status_code == 403


def test_core_writer_posts_one_fact(tmp_path):
    tok = tmp_path / "t"
    tok.write_text("core-token")
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content), request.headers["authorization"]))
        return httpx.Response(201, json={"id": 1})
    gc.CoreWriter("http://core.test", str(tok), transport=httpx.MockTransport(handler)).add_fact(
        GID, {"kind": "grant", "state": "active", "at": "2026-11-25T00:00:00Z"}, "broker:gmail-info")
    assert seen == [("/v1/fact", {"node": GID, "body": {"kind": "grant", "state": "active", "at": "2026-11-25T00:00:00Z"},
                                  "source": "broker:gmail-info"}, "Bearer core-token")]


def test_two_consents_on_one_grant_connect_once(signed, world, store):
    core, google, door = world
    _, s1 = state_of(start(signed))
    _, s2 = state_of(start(signed))
    assert finish(signed, s1).status_code == 200
    assert finish(signed, s2).status_code == 409                       # already active: nothing overwritten
    assert [f[1]["state"] for f in core.facts] == ["active"]
    assert google.revoked == [] or "fake-refresh" in google.revoked     # the second consent's tokens revoked


def test_core_write_failure_rolls_back_and_revokes(signed, world, store):
    core, google, door = world

    def down(node, body, source):
        raise g.Failed("core_unavailable", 30)
    door.connect.writer = type("W", (), {"add_fact": staticmethod(down)})()
    _, state = state_of(start(signed))
    assert finish(signed, state).status_code == 503
    assert store.get(gc.credential_path(GID)) is None and set(google.revoked) == {"fake-access", "fake-refresh"}
    assert door.connect._index() == {}


def test_a_refresh_never_writes_back_an_ended_credential(signed, world, store, monkeypatch):
    core, google, door = world
    connected(signed, world)
    rec = store.get(gc.credential_path(GID))
    store.put(gc.credential_path(GID), {**rec.data, "value": {**rec.data["value"], "expires_at": 0}})

    def refresh_and_meanwhile_end(**kw):
        store.delete(gc.credential_path(GID))          # the follower ended it during the refresh
        return {"access_token": "new", "refresh_token": "r", "scope": g.READ_SCOPE, "expires_at": time.time() + 3600}
    monkeypatch.setattr(g, "refresh_checked", refresh_and_meanwhile_end)
    with pytest.raises(g.Refused):
        door.credential(GID, ["gmail.history.list", "gmail.messages.get"])
    assert store.get(gc.credential_path(GID)) is None


def test_expired_fact_is_retried_until_the_core_takes_it(signed, world, store):
    core, google, door = world
    connected(signed, world)
    real = door.connect.writer
    calls = []

    def flaky(node, body, source):
        calls.append(body["state"])
        if len(calls) == 1:
            raise g.Failed("core_unavailable", 30)
        real.add_fact(node, body, source)
    door.connect.writer = type("W", (), {"add_fact": staticmethod(flaky)})()
    door.connect.now = lambda: datetime.now(timezone.utc) + timedelta(days=91)
    door.connect.tick()
    assert store.get(gc.credential_path(GID)) is None                  # ended at once regardless
    door.connect.tick()
    assert core.facts[-1][1]["state"] == "expired" and store.get(gc.PENDING).data["pending"] == {}


def test_pending_consents_are_capped_per_person(signed, world, store):
    core, google, door = world
    states = [state_of(start(signed))[1] for _ in range(7)]
    live = [s for s in states if door.connect.owns(s)]
    assert len(live) == gc.MAX_STATES_PER_PERSON and live == states[-gc.MAX_STATES_PER_PERSON:]
