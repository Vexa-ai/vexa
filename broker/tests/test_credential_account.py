"""A Connection keyed by the person's own accounts at the broker (the calendar integration of 30 Nov 2026, with a made-up service): a Connection keyed by the person's own accounts (`credential.provider`), the Grant
made active once they hold a ready account, the person's hook of a Connection and its `account` events, the generic `token` hook, the
one-time rewrite of the old `stripe` and `vexa` hook rows, a call's body/query templates with {hook.url} and {hook.token}, and what a
Connection with these blocks must look like (connections.fits). The upstream is an httpx MockTransport; nothing reaches a network."""
from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from conftest import OWNER, SENDERS, STRIPE, STRIPE_SPEC, VEXA_SPEC
from vexa_broker.google import providers
from vexa_broker.connections import catalog as cx, grants as gr, hook_specs
from vexa_broker.calls import declared_call
from vexa_broker.hooks import facts as hf, receive as routes_hooks
from vexa_broker.calls import mail_form, request as rr
from vexa_broker.hooks.connection_hooks import ConnectionHooks
from vexa_broker.outside.faults import UpstreamFault
from vexa_broker.connections import limits
from test_declared_connection import AUTO, BROKER_ID, FakeCore, GRANT, OTHER, PERSON, Upstream
from test_hooks import STRIPE_SECRET, events, stripe_event, stripe_header, vexa_event, vexa_headers

#: a made-up Connection keyed by the person's own accounts, shaped like the connectors package's (hook, watch body, events query)
CAL = json.loads('''{
 "kind": "Connection",
 "name": "acme-cal",
 "host": "api.acme-cal.test",
 "auth": "person",
 "credential": {
  "provider": "acme_cal",
  "oauth2": {
   "client": "acme",
   "authorize": "https://login.acme-cal.test/oauth/authorize",
   "token": "https://login.acme-cal.test/oauth/token",
   "scopes": [
    "items.read"
   ],
   "account": {
    "call": "items.list",
    "at": "items.0.id"
   }
  }
 },
 "grant_days": 365,
 "hook": {
  "scheme": "token",
  "spec": {
   "token_header": "x-acme-channel-token",
   "id_headers": [
    "x-acme-channel-id",
    "x-acme-message-number"
   ],
   "keep_headers": [
    "x-acme-channel-id",
    "x-acme-resource-id",
    "x-acme-resource-state",
    "x-acme-channel-expiration"
   ]
  }
 },
 "calls": {
  "items.watch": {
   "method": "POST",
   "path": "/v3/lists/{resource}/events/watch",
   "args": [
    "resource",
    "channel_id"
   ],
   "body": {
    "id": "{channel_id}",
    "type": "web_hook",
    "address": "{hook.url}",
    "token": "{hook.token}"
   },
   "money": false,
   "cap": {
    "n": 20,
    "per": "hour"
   },
   "keep": [
    "id",
    "resourceId",
    "expiration"
   ]
  },
  "items.unwatch": {
   "method": "POST",
   "path": "/v3/channels/stop",
   "args": [
    "channel_id",
    "resource_id"
   ],
   "body": {
    "id": "{channel_id}",
    "resourceId": "{resource_id}"
   },
   "money": false,
   "cap": {
    "n": 20,
    "per": "hour"
   }
  },
  "items.events": {
   "method": "GET",
   "path": "/v3/lists/{resource}/events",
   "args": [
    "resource",
    "sync_token",
    "pageToken",
    "timeMin",
    "singleEvents",
    "maxResults"
   ],
   "query": {
    "syncToken": "{sync_token}"
   },
   "money": false,
   "cap": {
    "n": 120,
    "per": "hour"
   },
   "keep": [
    "nextSyncToken",
    "nextPageToken",
    "items.id",
    "items.iCalUID",
    "items.status",
    "items.summary",
    "items.start.dateTime",
    "items.start.date",
    "items.end.dateTime",
    "items.hangoutLink",
    "items.location",
    "items.conferenceData.entryPoints.uri",
    "items.conferenceData.entryPoints.entryPointType",
    "items.attendees.self",
    "items.attendees.responseStatus",
    "items.organizer.self",
    "items.creator.self",
    "items.description"
   ]
  },
  "items.list": {
   "method": "GET",
   "path": "/v3/users/me/listIndex",
   "args": [
    "minAccessRole",
    "maxResults"
   ],
   "money": false,
   "cap": {
    "n": 60,
    "per": "hour"
   },
   "keep": [
    "items.id",
    "items.summary",
    "items.primary",
    "items.accessRole",
    "nextPageToken"
   ]
  }
 }
}''')
PUBLIC_IP = "93.184.216.34"
BASE = "https://broker.example.test"
TOKEN_SPEC = CAL["hook"]["spec"]


class Conns:
    def __init__(self, *bodies):
        self.by = {b["name"]: b for b in bodies}

    def get(self, name):
        return self.by.get(name)

    def names(self):
        return sorted(self.by)

    def node_of(self, name):
        return "77777777-7777-4777-8777-777777777777" if name in self.by else None

    def refresh(self):
        return self.names()

    def current(self):
        return True


class Writer:
    def __init__(self):
        self.facts = []

    def add_fact(self, node, body, source):
        self.facts.append((node, body, source))


class Hooks:
    """records the account events a Door asks for"""

    def __init__(self):
        self.events = []

    def account(self, person, provider, account, state):
        self.events.append((person, provider, account, state))
        return 1


def a_token(**kw):
    return {"access_token": "tok-live", "refresh_token": "ref-1", "expires_at": time.time() + 3600, "scope": "s", **kw}


@pytest.fixture
def world(broker, store, signed, connection, ready, monkeypatch):
    up = Upstream()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(up.handler))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [PUBLIC_IP])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    key = Ed25519PrivateKey.generate()
    core = FakeCore()
    core.add(GRANT, connection="acme-cal", state=None)
    kept = broker.kept_answers = rr.KeptAnswers(broker)
    door = rr.Door(broker, core_public_key=key.public_key(), broker_id=BROKER_ID, grants=core, kept=kept, cap=mail_form.DraftCap())
    door.connections = Conns(copy.deepcopy(CAL))
    monkeypatch.setitem(cx.PINS, "acme-cal", {**cx.PINS["acme-cal"], "calls": {c: cx.digest(d) for c, d in CAL["calls"].items()},
                                                 "provider": CAL["credential"]["provider"]})   # its calls and token store pinned
    door.keys = gr.KeptKeys(broker, grants=core, kept=kept)
    door.writer = Writer()
    door.hooks = Hooks()

    def account(person=PERSON, provider="acme_cal", status="ready", token=None, label="Cal"):
        cid = connection(provider, label, actor=person)
        ready(cid)
        broker.put(cid, {"value": token or a_token()}, owner=person)
        if status != "ready":
            broker.sql("UPDATE connections SET status=? WHERE id=?", (status, cid))
        return cid
    w = SimpleNamespace(door=door, core=core, up=up, account=account, broker=broker, store=store, key=key)
    return w


def refused(fn, reason, *a, **kw):
    with pytest.raises(gr.Refused) as e:
        fn(*a, **kw)
    assert e.value.reason == reason, e.value.reason


# ── account_key ───────────────────────────────────────────────────────────────────────────────
def test_account_key_gives_the_persons_ready_account_token(world):
    cid = world.account()
    assert world.door.account_key(PERSON, "acme_cal", cid) == "tok-live"


@pytest.mark.parametrize("bad", [None, "", 7, "not-hex", "A" * 32, "a" * 31, "a" * 33, ["a" * 32]])
def test_account_key_needs_an_account_id_of_the_right_form(world, bad):
    refused(world.door.account_key, "account_required", PERSON, "acme_cal", bad)


def test_account_key_refuses_another_persons_account_and_says_nothing_about_it(world):
    cid = world.account(person=OTHER)
    refused(world.door.account_key, "account_unavailable", PERSON, "acme_cal", cid)
    refused(world.door.account_key, "account_unavailable", PERSON, "acme_cal", "f" * 32)      # a made-up id: the same word


def test_account_key_refuses_an_account_that_is_not_ready(world):
    for status in ("awaiting_user", "disconnected", "deleted"):
        refused(world.door.account_key, "account_unavailable", PERSON, "acme_cal", world.account(status=status))


def test_account_key_refuses_an_account_of_another_provider(world, broker):
    cid = world.account()
    broker.sql("UPDATE connections SET provider='gmail' WHERE id=?", (cid,))
    refused(world.door.account_key, "account_unavailable", PERSON, "acme_cal", cid)


def test_account_key_refuses_an_account_with_no_token_stored(world, broker):
    cid = world.account(token={"refresh_token": "r", "expires_at": 0})
    refused(world.door.account_key, "account_unavailable", PERSON, "acme_cal", cid)


def test_account_key_refreshes_a_token_near_expiry_and_stores_the_new_one(world, store):
    cid = world.account(token=a_token(expires_at=time.time() + 5))
    fresh = {"access_token": "tok-new", "expires_at": time.time() + 3600, "scope": "s", "refresh_token": "ref-1"}
    with patch.object(providers, "tokens", return_value=fresh) as exchange:
        assert world.door.account_key(PERSON, "acme_cal", cid) == "tok-new"
    assert exchange.call_args.kwargs["refresh"] == "ref-1"
    assert store.rows[cid][-1]["value"]["access_token"] == "tok-new" and store.rows[cid][-1]["owner"] == PERSON


def test_account_key_does_not_refresh_a_live_token(world):
    cid = world.account()
    with patch.object(providers, "tokens") as exchange:
        world.door.account_key(PERSON, "acme_cal", cid)
    exchange.assert_not_called()


def test_account_key_says_reconnect_when_the_provider_refuses_and_unavailable_when_it_is_down(world):
    cid = world.account(token=a_token(expires_at=0))
    with patch.object(providers, "tokens", side_effect=providers.Declined("revoked", "invalid_grant")):
        refused(world.door.account_key, "account_reconnect", PERSON, "acme_cal", cid)
    with patch.object(providers, "tokens", side_effect=UpstreamFault("provider", "unreachable", "down")):
        with pytest.raises(gr.Failed) as e:
            world.door.account_key(PERSON, "acme_cal", cid)
    assert e.value.reason == "provider_unavailable"
    nothing = world.account(token=a_token(expires_at=0, refresh_token=""))
    refused(world.door.account_key, "account_reconnect", PERSON, "acme_cal", nothing)


# ── the call: account is a request argument of a `credential` Connection, never a call argument ────────────
def listed(world, **args):
    world.core.add(GRANT, connection="acme-cal", state="active")
    req = {"connection": "acme-cal", "call": "items.list", "args": args, "as": PERSON, "grant": GRANT, "run_as": None}
    return world.door.run_listed(req, world.door.connections.get("acme-cal"))


def test_a_credential_connection_call_uses_the_named_accounts_token(world):
    cid = world.account()
    world.up.answers["/v3/users/me/listIndex"] = (200, {"items": [{"id": "c1", "summary": "Work", "secret": "x"}]})
    out = listed(world, account=cid, maxResults=5)
    assert out == {"items": [{"id": "c1", "summary": "Work"}]}
    req = world.up.requests[-1]
    assert req.headers["authorization"] == "Bearer tok-live" and dict(req.url.params) == {"maxResults": "5"}      # `account` is not sent upstream


def test_a_call_that_names_no_account_uses_the_one_signed_in_for_this_connection_and_never_chooses(world):
    """the brain names none: else no calendar that was connected is ever read"""
    world.up.answers["/v3/users/me/listIndex"] = (200, {"items": []})
    world.account(label="another-connection", token=a_token(access_token="tok-another"))
    world.account(person=OTHER, label="acme-cal", token=a_token(access_token="tok-of-somebody-else"))
    refused(listed, "account_required", world)
    world.account(label="acme-cal")
    assert listed(world) == {"items": []}
    assert [r.headers["authorization"] for r in world.up.requests] == ["Bearer tok-live"]
    world.account(label="acme-cal")
    refused(listed, "account_required", world)


def test_a_credential_connection_call_without_a_kept_key_or_with_the_wrong_account_sends_nothing(world):
    refused(listed, "account_required", world)
    refused(listed, "account_unavailable", world, account=world.account(person=OTHER))
    assert world.up.requests == []


def test_account_is_not_an_argument_of_a_connection_with_no_credential(world, monkeypatch):
    plain = copy.deepcopy(CAL)
    del plain["credential"]
    assert cx.call_pinned(plain, "items.list") == "call_unpinned"      # its pin names a token store the body no longer does
    monkeypatch.setitem(cx.PINS, "acme-cal", {k: v for k, v in cx.PINS["acme-cal"].items() if k != "provider"})
    with pytest.raises(gr.Refused) as e:
        world.door.run_listed({"connection": "acme-cal", "call": "items.list", "args": {"account": "a" * 32}, "as": PERSON,
                               "grant": GRANT, "run_as": None}, plain)
    assert e.value.reason == "undeclared_argument"


@pytest.mark.parametrize("ends", ["the account", "the account it named", "the Grant", "another account came"])
def test_an_answer_is_given_again_only_while_the_same_might_be_asked_anew(world, ends):
    world.core.add(GRANT, connection="acme-cal", state="active")
    world.up.answers["/v3/users/me/listIndex"] = (200, {"items": [{"id": "c1", "summary": "Anna at the doctor"}]})
    account, rid = world.account(label="acme-cal"), str(uuid.uuid4())

    def asks():
        req = {"v": 1, "request_id": rid, "connection": "acme-cal", "call": "items.list", "args": {"account": account} if ends == "the account it named" else {}, "as": PERSON, "grant": GRANT}
        return world.door._answer(req, rid, rr.fingerprint(req))
    first = asks()
    assert (first["status"], asks(), len(world.up.requests)) == ("ok", first, 1)
    if ends == "the Grant":
        world.core.states[GRANT].insert(0, {"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": datetime.now(timezone.utc).isoformat()}})
    else:
        world.broker.end_account({"actor": PERSON, "session": "", "role": "human"}, account)
        assert [row for row in world.store.rows if "brain-answer-" in row] == []
    if ends == "another account came":
        world.account(label="acme-cal")
        world.up.answers["/v3/users/me/listIndex"] = (200, {"items": []})
        assert asks()["answer"] == {"items": []}
    else:
        assert (asks()["status"], len(world.up.requests)) == ("refused", 1)


def test_a_credential_connection_call_still_refuses_an_argument_it_does_not_list(world):
    cid = world.account()
    refused(listed, "undeclared_argument", world, account=cid, foo=1)


def test_a_sign_in_that_the_service_ended_ends_the_grant_and_connecting_again_works(world):
    """Google does so after seven days with an app under trial: the brain has to hear of it, else its page says «connected» and nothing is read"""
    world.up.answers["/v3/users/me/listIndex"] = (200, {"items": []})
    world.account(label="acme-cal", token=a_token(expires_at=0))
    with patch.object(providers, "tokens", side_effect=providers.Declined("no", "invalid_grant")):
        refused(listed, "account_reconnect", world)
    (node, body, source), = world.door.writer.facts
    assert (node, body["kind"], body["state"], source) == (GRANT, "grant", "expired", "broker:acme-cal") and world.up.requests == []
    second = world.account(label="acme-cal", token=a_token(access_token="tok-again"))
    world.core.add(GRANT, connection="acme-cal", state=None)
    activate(world, account=second)
    assert listed(world) == {"items": []} and world.up.requests[-1].headers["authorization"] == "Bearer tok-again"


def test_a_renewal_that_fails_for_another_reason_ends_no_grant(world):
    """an app the service does not know now, or Connections not read yet: nothing the person could mend by signing in anew"""
    world.account(label="acme-cal", token=a_token(expires_at=0))
    for no in (providers.Declined("no", "invalid_client"), providers.Declined("no", ""), providers.ProviderError("not offered")):
        with patch.object(providers, "tokens", side_effect=no), pytest.raises(gr.Failed) as e:
            listed(world)
        assert e.value.reason == "provider_unavailable"
    assert world.door.writer.facts == []


def test_a_token_that_was_taken_back_before_its_time_is_renewed_once(world):
    """whoever takes the permission back at the service itself: the token is over at once, though it says an hour"""
    world.account(label="acme-cal")
    world.up.answers["/v3/users/me/listIndex"] = (401, {})
    with patch.object(providers, "tokens", side_effect=providers.Declined("no", "invalid_grant")):
        refused(listed, "account_reconnect", world)
    assert [body["state"] for _, body, _ in world.door.writer.facts] == ["expired"]


# ── activate_account_grant ────────────────────────────────────────────────────────────────────
HUMAN = {"actor": PERSON, "session": "s", "role": "human"}


def activate(world, gid=GRANT, account=None, who=HUMAN):
    return world.door.activate_account_grant(gid, account or world.account(), who)


def test_activation_makes_the_grant_active_once_and_emits_the_connected_event(world):
    cid, said = world.account(), []
    world.door.sign_in = SimpleNamespace(connect_event=lambda *event: said.append(event))
    assert activate(world, account=cid) == {"grant": GRANT, "state": "active"}
    assert said == [(GRANT, "acme-cal", {"event_type": "grant.connected", "person": PERSON, "grant": GRANT, "account": cid})]     # the first reading begins by it
    (node, body, source), = world.door.writer.facts
    assert node == GRANT and body["kind"] == "grant" and body["state"] == "active" and source == "broker:acme-cal"
    assert world.door.hooks.events == [(PERSON, "acme_cal", cid, "connected")]


def test_activation_of_a_grant_already_active_writes_no_second_fact(world):
    world.core.add(GRANT, connection="acme-cal", state="active")
    assert activate(world)["state"] == "active"
    assert world.door.writer.facts == []


@pytest.mark.parametrize("role", ["agent", "sensors", ""])
def test_only_the_person_makes_a_grant_active(world, role):
    refused(activate, "person_only", world, who={**HUMAN, "role": role})
    assert world.door.writer.facts == []


@pytest.mark.parametrize("gid", [None, "", "not-a-uuid", 5])
def test_a_grant_id_that_is_no_uuid_is_missing(world, gid):
    refused(activate, "grant_missing", world, gid=gid)


def test_an_account_id_of_the_wrong_form_is_a_missing_grant(world):
    refused(world.door.activate_account_grant, "grant_missing", GRANT, "nope", HUMAN)


def test_an_unknown_grant_and_a_node_that_is_no_grant_are_missing(world):
    refused(activate, "grant_missing", world, gid=str(uuid.uuid4()))
    world.core.grants[GRANT]["body"]["kind"] = "Card"
    refused(activate, "grant_missing", world)


def test_a_grant_written_by_or_naming_someone_else_is_void(world):
    other = str(uuid.uuid4())
    world.core.add(other, person=PERSON, by=OTHER, connection="acme-cal", state=None)
    refused(activate, "grant_void", world, gid=other)
    world.core.add(other, person=OTHER, by=PERSON, connection="acme-cal", state=None)
    refused(activate, "grant_void", world, gid=other)
    world.core.add(other, person=OTHER, connection="acme-cal", state=None)
    refused(activate, "grant_void", world, gid=other)        # written by OTHER for OTHER: the caller is PERSON
    assert world.door.writer.facts == []


def test_a_grant_on_a_connection_that_has_no_credential_or_does_not_exist_is_refused(world):
    plain = str(uuid.uuid4())
    world.door.connections.by["example-feed"] = {"kind": "Connection", "name": "example-feed", "host": "api.example.test", "auth": "person"}
    world.core.add(plain, connection="example-feed", state=None)
    refused(activate, "undeclared_connection", world, gid=plain)
    world.core.add(plain, connection="no-such", state=None)
    refused(activate, "undeclared_connection", world, gid=plain)


def test_an_expired_or_unreadable_expiry_grant_is_refused(world):
    gone = str(uuid.uuid4())
    world.core.add(gone, connection="acme-cal", state=None, written=datetime.now(timezone.utc) - timedelta(days=400), days=365)
    refused(activate, "grant_expired", world, gid=gone)
    world.core.grants[gone]["body"]["expires"] = "never"
    refused(activate, "grant_expired", world, gid=gone)
    world.core.grants[gone]["body"]["expires"] = None
    refused(activate, "grant_expired", world, gid=gone)


@pytest.mark.parametrize("state", ["revoked", "expired"])
def test_an_ended_grant_is_not_made_active_again(world, state):
    world.core.add(GRANT, connection="acme-cal", state=state)
    refused(activate, "grant_inactive", world)
    assert world.door.writer.facts == []


def test_the_account_must_be_the_persons_ready_account_of_the_connections_provider(world, broker):
    refused(activate, "account_unavailable", world, account=world.account(person=OTHER))
    refused(activate, "account_unavailable", world, account=world.account(status="awaiting_user"))
    wrong = world.account()
    broker.sql("UPDATE connections SET provider='gmail' WHERE id=?", (wrong,))
    refused(activate, "account_unavailable", world, account=wrong)
    refused(activate, "account_unavailable", world, account="e" * 32)
    assert world.door.writer.facts == [] and world.door.hooks.events == []


def test_the_grant_route_answers_the_state_and_the_fixed_reason(world, broker, keys, tmp_path):
    from fastapi.testclient import TestClient
    from vexa_broker.door import assertion
    from vexa_broker.app import create_app
    cid = world.account()
    client = TestClient(create_app(broker, routes="brain", door=world.door))
    human = Path(keys["human"]).read_bytes().strip()

    def post(account, body, actor=PERSON):
        raw = json.dumps(body, separators=(",", ":")).encode()
        path = "/api/connections/%s/grant" % account
        h = {"Content-Type": "application/json",
             assertion.HEADER: assertion.sign(human, role="human", actor=actor, session="s", method="POST", path=path, body=raw)}
        return client.post(path, content=raw, headers=h)
    ok = post(cid, {"grant": GRANT})
    assert ok.status_code == 200 and ok.json() == {"grant": GRANT, "state": "active"}
    no = post(cid, {"grant": str(uuid.uuid4())})
    assert no.status_code == 409 and no.json()["reason"] == "grant_missing"
    assert post(cid, {"grant": GRANT, "extra": 1}).json()["reason"] == "grant_missing"       # exactly {grant}
    assert post(cid, ["x"]).json()["reason"] == "grant_missing"
    assert post(cid, {"grant": GRANT}, actor=OTHER).json()["reason"] == "grant_void"


# ── connection_hooks: a person's hook of a Connection, and the account events ───────────────────────────────
@pytest.fixture
def hooks(broker, world):
    h = ConnectionHooks(broker, BASE)
    h.connections = world.door.connections
    broker.connection_hooks = h
    return h


def test_a_persons_hook_of_a_connection_is_made_once_and_found_again(hooks, broker, store):
    a = hooks.ensure(PERSON, CAL)
    assert a["url"].startswith(BASE + "/hooks/hk_") and len(a["token"]) == 64
    assert hooks.ensure(PERSON, CAL) == a                                  # found by (person, Connection), not made again
    rows = broker.sql("SELECT * FROM hooks WHERE actor=?", (PERSON,), rows=True)
    assert len(rows) == 1 and rows[0]["connection"] == "acme-cal" and rows[0]["scheme"] == "token"
    rec = store.rows["hooks/" + rows[0]["id"]][-1]
    assert rec["spec"] == TOKEN_SPEC and rec["owner"] == PERSON
    other = hooks.ensure(OTHER, CAL)
    assert other["url"] != a["url"] and other["token"] != a["token"]


def test_a_hook_with_no_public_base_or_no_hook_block_is_unavailable(broker, world):
    refused(ConnectionHooks(broker, "").ensure, "hook_unavailable", PERSON, CAL)
    plain = {k: v for k, v in CAL.items() if k != "hook"}
    refused(ConnectionHooks(broker, BASE).ensure, "hook_unavailable", PERSON, plain)


def test_account_events_are_kept_on_the_persons_hook_of_every_connection_of_that_provider(hooks, broker, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1_800_000_000.0)
    assert hooks.account(PERSON, "acme_cal", "a" * 32, "connected") == 1
    row = broker.sql("SELECT id FROM hooks WHERE actor=? AND connection='acme-cal'", (PERSON,), one=True)
    ev = broker.sql("SELECT event_id, body FROM hook_events WHERE hook=?", (row["id"],), rows=True)
    assert [e["event_id"] for e in ev] == ["%s:connected:1800000000" % ("a" * 32)]
    assert json.loads(ev[0]["body"]) == {"kind": "account", "person": PERSON, "account": "a" * 32, "state": "connected"}
    assert hooks.account(PERSON, "acme_cal", "a" * 32, "connected") == 1      # the same second: one event, still counted kept
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events", one=True)["n"] == 1
    monkeypatch.setattr(time, "time", lambda: 1_800_000_001.0)
    hooks.account(PERSON, "acme_cal", "a" * 32, "disconnected")
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events", one=True)["n"] == 2


def test_account_events_of_another_provider_or_an_unknown_state_write_nothing(hooks, broker):
    assert hooks.account(PERSON, "gmail", "a" * 32, "connected") == 0
    assert hooks.account(PERSON, "acme_cal", "a" * 32, "revoked") == 0
    assert broker.sql("SELECT COUNT(*) AS n FROM hook_events", one=True)["n"] == 0
    hooks.connections = None
    assert hooks.account(PERSON, "acme_cal", "a" * 32, "connected") == 0


def test_an_account_event_is_dropped_not_raised_when_the_hook_cannot_be_made(hooks, broker, monkeypatch):
    monkeypatch.setitem(limits._said, "connections_most", 0)
    assert hooks.account(PERSON, "acme_cal", "a" * 32, "connected") == 0


def test_disconnect_and_delete_send_an_account_event(world, hooks, broker, signed, connection, ready):
    cid = connection("acme_cal", "Cal", actor=PERSON)
    ready(cid)
    assert signed("human", "POST", f"/api/connections/{cid}/disconnect", actor=PERSON).status_code == 200
    cid2 = connection("acme_cal", "Cal2", actor=PERSON)
    ready(cid2)
    assert signed("human", "POST", f"/api/connections/{cid2}/delete", actor=PERSON).status_code == 200
    row = broker.sql("SELECT id FROM hooks WHERE actor=? AND connection='acme-cal'", (PERSON,), one=True)
    bodies = [json.loads(e["body"]) for e in broker.sql("SELECT body FROM hook_events WHERE hook=? ORDER BY seq", (row["id"],), rows=True)]
    assert [(b["account"], b["state"]) for b in bodies] == [(cid, "disconnected"), (cid2, "disconnected")]


def test_the_hook_of_an_account_ends_once_the_brain_was_told_that_the_last_one_is_disconnected(world, hooks, broker, signed, store, monkeypatch):
    monkeypatch.setitem(cx.PINS, "acme-cal", {**cx.PINS["acme-cal"], "hook": cx.digest(CAL["hook"])})
    told = []
    facts = broker.hook_facts = hf.HookFacts(broker, {}, SimpleNamespace(write=lambda node, body, source: told.append(body["body"]["state"]) or "written"))
    facts.connections = world.door.connections
    one, two = world.account(), world.account()

    def off(cid):
        assert signed("human", "POST", f"/api/connections/{cid}/disconnect", actor=PERSON).status_code == 200

    def living():
        return broker.sql("SELECT id FROM hooks WHERE actor=? AND revoked=0", (PERSON,), rows=True)

    off(one)
    assert facts.run_once() == 1 and len(living()) == 1            # the other account still needs it
    off(two)
    assert len(living()) == 1                                      # not before the brain was told
    assert facts.run_once() == 1 and told == ["disconnected", "disconnected"]
    assert living() == [] and not [path for path in store.rows if path.startswith("hooks/")]


STOP = {"call": "items.unwatch", "args": {"channel_id": "x_acme_channel_id", "resource_id": "x_acme_resource_id"}}


def test_what_a_service_sends_here_is_ended_there_before_the_key_of_the_account_goes(world, hooks, broker, signed, client, monkeypatch):
    conn = world.door.connections.by["acme-cal"] = {**CAL, "hook": {**CAL["hook"], "stop": STOP}}
    hooks.key_of, hooks.call, begun = world.door.account_key, declared_call.call, {}
    monkeypatch.setattr(cx, "call_pinned", lambda *a: "")
    world.up.answers["/v3/channels/stop"] = (200, {})
    for who, channels in ((PERSON, ("ch-1", "ch-1", "ch-2")), (OTHER, ("ch-of-another",))):
        mine = begun[who] = hooks.ensure(who, conn)
        for n, channel in enumerate(channels):
            assert ping(client, {"path": mine["url"].removeprefix(BASE)}, mine["token"], **{"x-acme-channel-id": channel, "x-acme-message-number": str(n)}).status_code == 200
    cid = world.account()
    assert signed("human", "POST", f"/api/connections/{cid}/disconnect", actor=PERSON).status_code == 200
    for thread in [t for t in threading.enumerate() if t.name == "hook-stop"]:
        thread.join(5)
    asked = [json.loads(q.content) for q in world.up.requests if q.url.path == "/v3/channels/stop"]
    assert asked == [{"id": "ch-2", "resourceId": "res-1"}, {"id": "ch-1", "resourceId": "res-1"}]       # each once, and nobody else's


@pytest.mark.parametrize("stop", [{"call": "items.none", "args": STOP["args"]}, {"call": "items.unwatch", "args": {"channel_id": "x_acme_channel_id"}},
                                  {"call": "items.unwatch", "args": {**STOP["args"], "resource_id": "x_not_kept"}}, "items.unwatch"])
def test_a_stop_that_names_no_call_or_no_kept_header_is_refused(stop):
    assert cx.fits(edit(hook={**CAL["hook"], "stop": STOP})) == ""
    assert cx.fits(edit(hook={**CAL["hook"], "stop": stop})) == "hook stop"


def test_the_callback_answer_names_the_provider(signed, connection, store):
    cid = connection("acme_cal")
    q = signed("human", "POST", f"/api/connections/{cid}/authorize").json()["authorize_url"]
    from urllib.parse import parse_qs, urlencode, urlsplit
    state = parse_qs(urlsplit(q).query)["state"][0]
    with patch.object(providers, "tokens", return_value={"access_token": "t", "expires_at": 0, "scope": ""}):
        r = signed("human", "GET", "/api/auth/callback?" + urlencode({"state": state, "code": "c"}))
    assert r.json() == {"connection_id": cid, "status": "connected", "provider": "acme_cal"}


# ── a call's body and query templates, with the person's hook ───────────────────────────────────────────────
def call(world, name, args, hooks=None, person=PERSON):
    return declared_call.call(world.door.connections.get("acme-cal"), name, args, "tok", person=person, hooks=hooks)


def test_items_watch_fills_the_body_from_the_arguments_and_the_persons_hook(world, hooks):
    world.up.answers["/v3/lists/primary/events/watch"] = (200, {"id": "ch1", "resourceId": "r1", "expiration": "9", "token": "ECHO", "address": "x"})
    out = call(world, "items.watch", {"resource": "primary", "channel_id": "ch1"}, hooks)
    assert out == {"id": "ch1", "resourceId": "r1", "expiration": "9"}                   # only the named fields: the echoed token never comes back
    req = world.up.requests[-1]
    body = json.loads(req.content)
    mine = hooks.ensure(PERSON, CAL)
    assert body == {"id": "ch1", "type": "web_hook", "address": mine["url"], "token": mine["token"]} and req.method == "POST"


def test_a_hook_place_with_no_hooks_or_no_person_is_refused_and_nothing_is_sent(world, hooks):
    refused(call, "hook_unavailable", world, "items.watch", {"resource": "p", "channel_id": "c"}, None)
    refused(call, "hook_unavailable", world, "items.watch", {"resource": "p", "channel_id": "c"}, hooks, "")
    assert world.up.requests == []


def test_a_query_template_leaves_out_a_missing_argument_and_fills_a_present_one(world):
    call(world, "items.events", {"resource": "primary", "sync_token": "S1", "maxResults": 50})
    assert dict(world.up.requests[-1].url.params) == {"syncToken": "S1", "maxResults": "50"}
    call(world, "items.events", {"resource": "primary", "timeMin": "2026-11-30T00:00:00Z"})
    assert dict(world.up.requests[-1].url.params) == {"timeMin": "2026-11-30T00:00:00Z"}


def test_a_body_place_keeps_a_numbers_type_and_text_is_filled_in_longer_strings():
    out = declared_call.template({"n": "{n}", "s": "id-{n}-x", "keep": 1, "gone": "{missing}", "deep": {"a": "{n}"}, "l": ["{n}", "{missing}"]},
                                 {"n": 7}, set(), None)
    assert out == {"n": 7, "s": "id-7-x", "keep": 1, "deep": {"a": 7}, "l": [7]}


@pytest.mark.parametrize("args", [{"n": True}, {"n": ["a"]}, {"n": {"a": 1}}])
def test_a_body_place_refuses_an_argument_that_is_no_text_or_number(args):
    with pytest.raises(gr.Refused):
        declared_call.template({"n": "{n}"}, args, set(), None)
    with pytest.raises(gr.Refused):
        declared_call.template({"n": "a-{n}"}, args, set(), None)


# ── the generic `token` hook: a bodyless ping that echoes the hook's own token ──────────────────────────────
def make_token_hook(signed, spec=TOKEN_SPEC, actor=OWNER):
    r = signed("human", "POST", "/api/hooks", {"label": "Ping", "scheme": "token", "spec": spec}, actor=actor)
    assert r.status_code == 200, r.text
    return r.json()


def ping(client, h, token=None, **headers):
    hd = {"x-acme-channel-id": "ch-1", "x-acme-message-number": "4", "x-acme-resource-state": "exists", "x-acme-resource-id": "res-1"}
    if token is not None:
        hd["x-acme-channel-token"] = token
    hd.update(headers)
    return client.post(h["path"], content=b"", headers={k: v for k, v in hd.items() if v is not None})


def test_a_token_ping_is_kept_with_the_headers_the_spec_names_and_an_id_from_the_id_headers(signed, client):
    h = make_token_hook(signed)
    assert len(h["secret"]) == 64 and h["scheme"] == "token"
    r = ping(client, h, h["secret"])
    assert r.status_code == 200 and r.json() == {"received": True}
    page = events(signed, h["hook_id"]).json()
    assert page["scheme"] == "token" and len(page["items"]) == 1
    item = page["items"][0]
    assert item["event_id"] == "ch-1:4"
    assert abs(gr.parse_time(item["event"].pop("at")).timestamp() - time.time()) < 60
    assert item["event"] == {"x_acme_channel_id": "ch-1", "x_acme_resource_id": "res-1", "x_acme_resource_state": "exists", "x_acme_channel_expiration": "",
                             "person": OWNER}                                # said by the broker: no header names it
    assert h["secret"] not in json.dumps(page)


def test_a_token_ping_with_a_missing_or_wrong_token_is_refused_and_nothing_is_kept(signed, client):
    h = make_token_hook(signed)
    assert ping(client, h, None).status_code == 401
    assert ping(client, h, "wrong-token").status_code == 401
    assert ping(client, h, h["secret"][:-1]).status_code == 401
    assert ping(client, h, h["secret"].upper()).status_code == 401
    assert events(signed, h["hook_id"]).json()["items"] == []


def test_a_token_ping_missing_an_id_header_is_refused_and_a_redelivery_is_one_event(signed, client):
    h = make_token_hook(signed)
    assert ping(client, h, h["secret"], **{"x-acme-message-number": None}).status_code == 400
    assert ping(client, h, h["secret"], **{"x-acme-channel-id": ""}).status_code == 400
    assert ping(client, h, h["secret"], **{"x-acme-message-number": "x" * 121}).status_code == 400
    assert ping(client, h, h["secret"]).status_code == 200
    assert ping(client, h, h["secret"]).status_code == 200
    assert ping(client, h, h["secret"], **{"x-acme-message-number": "5"}).status_code == 200
    assert [i["event_id"] for i in events(signed, h["hook_id"]).json()["items"]] == ["ch-1:4", "ch-1:5"]


def test_a_revoked_token_hook_takes_no_ping(signed, client):
    h = make_token_hook(signed)
    assert signed("human", "POST", f"/api/hooks/{h['hook_id']}/revoke").status_code == 200
    assert ping(client, h, h["secret"]).status_code == 404


@pytest.mark.parametrize("spec", [
    {}, {"token_header": "t", "id_headers": ["a"]}, {**TOKEN_SPEC, "extra": 1},
    {**TOKEN_SPEC, "token_header": "X-Upper"}, {**TOKEN_SPEC, "token_header": "x-acme-channel-id"},
    {**TOKEN_SPEC, "id_headers": []}, {**TOKEN_SPEC, "id_headers": ["a", "b", "c", "d", "e"]}, {**TOKEN_SPEC, "id_headers": ["a", "a"]},
    {**TOKEN_SPEC, "keep_headers": ["k%d" % i for i in range(9)]}, {**TOKEN_SPEC, "keep_headers": "x"},
    {**TOKEN_SPEC, "keep_headers": ["x-acme-channel-token"]},
])
def test_a_token_spec_that_is_not_exactly_the_contract_is_refused_at_creation(signed, spec):
    assert signed("human", "POST", "/api/hooks", {"label": "x", "scheme": "token", "spec": spec}).status_code == 400


@pytest.mark.parametrize("spec", [
    {}, {"format": "t-v1"}, {**STRIPE_SPEC, "format": "md5"}, {**STRIPE_SPEC, "timestamp_header": "x-ts"},
    {**VEXA_SPEC, "timestamp_header": None}, {**VEXA_SPEC, "timestamp_header": VEXA_SPEC["signature_header"]},
    {**STRIPE_SPEC, "signature_header": "Stripe-Signature"}, {**STRIPE_SPEC, "id_field": "a..b"}, {**STRIPE_SPEC, "extra": 1},
])
def test_an_hmac_spec_that_is_not_the_contract_is_refused_at_creation(signed, spec):
    assert signed("human", "POST", "/api/hooks", {"label": "x", "scheme": "hmac", "spec": spec}).status_code == 400


def test_an_hmac_hook_reads_its_event_id_from_the_specs_dotted_field(signed, client):
    spec = {"format": "t-v1", "signature_header": "x-sig", "id_field": "data.id"}
    r = signed("human", "POST", "/api/hooks", {"label": "x", "scheme": "hmac", "spec": spec, "secret": "s3cret"})
    raw = json.dumps({"data": {"id": "ev-9"}}).encode()
    t = str(int(time.time()))
    import hashlib, hmac as hm
    sig = "t=%s,v1=%s" % (t, hm.new(b"s3cret", f"{t}.".encode() + raw, hashlib.sha256).hexdigest())
    assert client.post(r.json()["path"], content=raw, headers={"x-sig": sig}).status_code == 200
    assert events(signed, r.json()["hook_id"]).json()["items"][0]["event_id"] == "ev-9"
    assert client.post(r.json()["path"], content=json.dumps({"data": {}}).encode(), headers={"x-sig": sig.replace(sig[-4:], "0000")}).status_code == 401


# ── the old words: read as hmac, never rewritten (a rollback to the broker before this one still reads them) ─────────
def legacy(broker, store, word, secret, actor=OWNER, record=True):
    hid = "hk_" + uuid.uuid4().hex
    broker.sql("INSERT INTO hooks(id, actor, scheme, label, created, revoked) VALUES (?,?,?,?,?,0)", (hid, actor, word, "old", time.time()))
    if record:
        broker.put("hooks/" + hid, {"value": secret, "scheme": word}, owner=actor)
    return hid


def test_the_old_words_read_as_hmac_with_the_spec_their_word_meant():
    assert hook_specs.read_as("stripe", None) == ("hmac", STRIPE_SPEC)
    assert hook_specs.read_as("vexa", None) == ("hmac", VEXA_SPEC)
    assert hook_specs.read_as("token", {"x": 1}) == ("token", {"x": 1})


def test_a_request_signed_the_old_way_still_verifies_and_its_row_is_never_rewritten(broker, store, signed, client):
    s = legacy(broker, store, "stripe", STRIPE_SECRET)
    v = legacy(broker, store, "vexa", "vexa-secret")
    raw = stripe_event("evt_old")
    assert client.post("/hooks/" + s, content=raw, headers={"Stripe-Signature": stripe_header(STRIPE_SECRET, raw)}).status_code == 200
    raw = vexa_event("m1")
    assert client.post("/hooks/" + v, content=raw, headers=vexa_headers("vexa-secret", raw)).status_code == 200
    assert events(signed, s).json()["items"][0]["event_id"] == "evt_old" and events(signed, v).json()["items"][0]["event_id"] == "m1"
    raw = stripe_event("evt_bad")
    assert client.post("/hooks/" + s, content=raw, headers={"Stripe-Signature": stripe_header("whsec_wrong", raw)}).status_code == 401
    for hid, word in ((s, "stripe"), (v, "vexa")):            # the row and its record keep their word: nothing is rewritten
        assert broker.sql("SELECT scheme FROM hooks WHERE id=?", (hid,), one=True)["scheme"] == word
        assert store.rows["hooks/" + hid][-1]["scheme"] == word and "spec" not in store.rows["hooks/" + hid][-1]


# ── Connection.fits: credential, hook, body and query ─────────────────────────────────────────────
def edit(**change):
    c = copy.deepcopy(CAL)
    for k, v in change.items():
        if v is None:
            c.pop(k, None)
        else:
            c[k] = v
    return c


def with_call(name, **change):
    c = copy.deepcopy(CAL)
    c["calls"][name] = {**c["calls"].get(name, {}), **change}
    return c


def test_the_made_up_connection_itself_fits_and_is_pinned():
    assert cx.fits(CAL) == "" and cx.pinned(CAL, {"acme-cal": {"host": CAL["host"], "key_header": None}}) == ""


@pytest.mark.parametrize("what,body,why", [
    ("a provider that is no store name", edit(credential={"provider": "Acme Cal"}), "credential"),
    ("extra keys", edit(credential={"provider": "acme_cal", "scope": "x"}), "credential"),
    ("no provider", edit(credential={}), "credential"),
    ("not an object", edit(credential="acme_cal"), "credential"),
    ("auth service", edit(auth="service"), "credential"),
    ("auth none", edit(auth="none"), "credential"),
    ("a key header", edit(key_header="X-API-Key"), "credential"),
    ("a sign-in", edit(sign_in={"call": "x"}), "credential"),
    ("a call listing account", with_call("items.list", args=["account"]), "credential"),
])
def test_a_credential_connection_must_be_person_keyed_by_a_known_provider_alone(what, body, why):
    assert cx.fits(body) == why, what


@pytest.mark.parametrize("what,body,why", [
    ("body on a GET", with_call("items.list", body={"a": "{maxResults}"}), "call body"),
    ("query on a POST", with_call("items.watch", query={"a": "{channel_id}"}), "call query"),
    ("a body place that is no listed argument", with_call("items.unwatch", body={"id": "{nope}"}), "call body"),
    ("a query place that is no listed argument", with_call("items.events", query={"syncToken": "{nope}"}), "call query"),
    ("a hook place in a query", with_call("items.events", query={"syncToken": "{hook.token}"}), "call query"),
    ("an empty body", with_call("items.unwatch", body={}), "call body"),
    ("a nested query", with_call("items.events", query={"a": {"b": "{sync_token}"}}), "call query"),
    ("a float in a body", with_call("items.unwatch", body={"id": 1.5}), "call body"),
    ("a bad key", with_call("items.unwatch", body={"a b": "{channel_id}"}), "call body"),
    ("four levels", with_call("items.unwatch", body={"a": {"b": {"c": {"d": "{channel_id}"}}}}), "call body"),
])
def test_a_body_or_query_template_must_fit(what, body, why):
    assert cx.fits(body) == why, what


def test_a_hook_place_needs_a_hook_block_with_a_scheme_and_a_keep_list():
    assert cx.fits(edit(hook=None)) == "call hook"                                      # the watch call names {hook.url}
    assert cx.fits(edit(hook={"path": "/hooks/x", "keep": ["a"]})) == "call hook"       # the old form has no scheme: the broker makes no hook from it
    nokeep = copy.deepcopy(CAL)
    del nokeep["calls"]["items.watch"]["keep"]
    assert cx.fits(nokeep) == "call hook"


@pytest.mark.parametrize("hook", [
    {"scheme": "token", "spec": TOKEN_SPEC, "keep": ["a"]},                    # a token hook keeps its spec's headers: no keep list
    {"scheme": "hmac", "spec": STRIPE_SPEC},                                    # an hmac hook needs the paths of the event to write
    {"scheme": "hmac", "spec": TOKEN_SPEC, "keep": ["id"]},                     # a spec of the other scheme
    {"scheme": "stripe", "spec": STRIPE_SPEC, "keep": ["id"]},                  # the old word
    {"scheme": "token"}, {"spec": TOKEN_SPEC}, {"scheme": "token", "spec": TOKEN_SPEC, "extra": 1}, "token", [],
])
def test_a_hook_block_that_is_not_one_of_the_two_forms_is_refused(hook):
    plain = copy.deepcopy(CAL)
    del plain["calls"]["items.watch"]
    plain["hook"] = hook
    assert cx.fits(plain) == "hook"


def test_both_hook_forms_fit_a_connection_that_names_no_hook_place():
    plain = copy.deepcopy(CAL)
    del plain["calls"]["items.watch"]
    assert cx.fits({**plain, "hook": {"scheme": "hmac", "spec": STRIPE_SPEC, "keep": ["id", "type"]}}) == ""
    assert cx.fits({**plain, "hook": {"scheme": "token", "spec": TOKEN_SPEC}}) == ""
    assert cx.fits({**plain, "hook": {"path": "/hooks/x-y", "signature": "t-v1", "keep": ["a"]}}) == ""
    assert cx.fits({**plain, "hook": {"path": "/nothooks/x"}}) == "hook"


def test_hook_specs_check_names_both_schemes_and_nothing_else():
    assert hook_specs.check("token", TOKEN_SPEC) == TOKEN_SPEC and hook_specs.check("hmac", STRIPE_SPEC) == STRIPE_SPEC
    with pytest.raises(ValueError):
        hook_specs.check("stripe", STRIPE_SPEC)
