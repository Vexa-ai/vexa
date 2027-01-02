"""The door of `POST /request` (calls/request.py) for whatever call is asked: the signature and the clock, one answer for one
request, answers kept for a day and dropped when the Grant ends, a duplicate that runs at the same time, and the door's settings.
What a call may be and what it gives is in test_declared_connection.py, whose made-up service this file asks."""
from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from conftest import PQ_KEY, PQ_NEXT, PQ_OTHER, pq_header, pq_pem
from test_declared_connection import BROKER_ID, GRANT, PERSON, _pinned, world  # noqa: F401  (the made-up service and its pins)
from vexa_broker import assemble
from vexa_broker.app import create_app
from vexa_broker.calls import request as rr


def written(rid=None, item="1", sent_at=None, **more):
    """the exact bytes of a request for one item; `item.get` has no cap"""
    req = {"v": 1, "request_id": rid or str(uuid.uuid4()), "connection": "example-feed", "call": "item.get", "args": {"item_id": item},
           "as": PERSON, "grant": GRANT, "sent_at": sent_at or datetime.now(timezone.utc).isoformat(), **more}
    return json.dumps(req, separators=(",", ":"), sort_keys=True).encode()


def post(send, body, key=None, pq=None, path="/request"):
    signature = base64.urlsafe_b64encode((key or send.key).sign(body)).rstrip(b"=").decode()
    headers = {"Brain-Signature": "ed25519=" + signature, "Content-Type": "application/json"}
    return send.client.post(path, content=body, headers={**headers, "Brain-Signature-PQ": pq(body)} if pq else headers)


def revoke(core):
    core.states[GRANT].insert(0, {"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": datetime.now(timezone.utc).isoformat()}})


# ---- who asks

def test_a_wrong_key_and_an_old_request_are_401_and_nothing_is_read(world):
    send, core, up = world
    old = (datetime.now(timezone.utc) - timedelta(seconds=61)).isoformat()
    assert post(send, written(), key=Ed25519PrivateKey.generate()).status_code == 401
    assert post(send, written(sent_at=old)).status_code == 401
    assert (up.requests, core.reads) == ([], 0)


def test_the_same_bytes_twice_are_a_replay(world):
    send, core, up = world
    body = written()
    assert [post(send, body).status_code for _ in range(2)] == [200, 401]


def test_with_no_door_configured_nothing_is_served(broker):
    assert TestClient(create_app(broker, routes="brain")).post("/request", content=b"{}").status_code == 503


def test_what_is_not_a_request_of_the_contract_is_refused(world):
    send, core, up = world
    assert post(send, written(url="https://evil.example")).status_code == 400
    assert post(send, written(args={"session_id": "x"})).status_code == 400
    assert post(send, written(args={"item_id": {"nested": 1}})).status_code == 400
    assert post(send, b'{"v": 1, "x": NaN}').status_code == 401
    assert post(send, b"{" + b" " * (rr.MAX_BODY + 1) + b"}").status_code == 413
    assert post(send, written(), path="/request/").status_code == 401
    assert up.requests == []


# ---- one answer for one request

def test_a_kept_answer_is_given_again_for_a_day_and_nothing_is_asked(world):
    send, core, up = world
    rid, clock = str(uuid.uuid4()), [time.time()]
    send.door.kept.clock = lambda: clock[0]
    first = post(send, written(rid)).json()
    assert first["status"] == "ok" and post(send, written(rid)).json() == first and len(up.requests) == 1
    clock[0] += 24 * 3600 + 1
    assert post(send, written(rid)).json()["status"] == "ok" and len(up.requests) == 2


def test_a_failed_answer_is_never_kept(world):
    send, core, up = world
    rid = str(uuid.uuid4())
    up.answers["/items/1"] = (503, {})
    assert post(send, written(rid)).json()["status"] == "failed"
    del up.answers["/items/1"]
    assert post(send, written(rid)).json()["status"] == "ok"


def test_what_was_refused_before_the_service_was_asked_is_looked_at_anew(world):
    """an agent and a run ask again with the number they had: once connected, it must go"""
    send, core, up = world
    rid, active = str(uuid.uuid4()), core.states[GRANT]
    core.states[GRANT] = []
    assert post(send, written(rid)).json()["reason"] == "grant_inactive"
    core.states[GRANT] = active
    assert post(send, written(rid)).json()["status"] == "ok"


def test_what_the_service_refused_is_kept(world):
    send, core, up = world
    rid = str(uuid.uuid4())
    up.answers["/items/1"] = (422, {})
    assert [post(send, written(rid)).json()["reason"] for _ in range(2)] == ["provider_refused"] * 2 and len(up.requests) == 1


@pytest.mark.parametrize("said", [
    {"error": {"code": 403, "message": "Rate Limit Exceeded", "errors": [{"domain": "usageLimits", "reason": "rateLimitExceeded", "message": "Rate Limit Exceeded"}]}},
    {"error": {"code": 403, "message": "User Rate Limit Exceeded", "errors": [{"domain": "usageLimits", "reason": "userRateLimitExceeded"}]}},
    {"error": {"code": 403, "message": "Calendar usage limits exceeded.", "errors": [{"domain": "usageLimits", "reason": "quotaExceeded"}]}},
    [{"errorCode": "REQUEST_LIMIT_EXCEEDED", "message": "TotalRequests Limit exceeded."}]])
def test_too_many_questions_are_no_refusal(world, said):
    """Google says it under 403 too: one busy minute must not take a calendar away for a day"""
    send, core, up = world
    rid = str(uuid.uuid4())
    up.answers["/items/1"] = (403, said)
    busy = post(send, written(rid)).json()
    assert (busy["status"], busy["reason"], busy["retry_after"]) == ("failed", "rate_limited", 60)
    del up.answers["/items/1"]
    assert post(send, written(rid)).json()["status"] == "ok"


@pytest.mark.parametrize("said", [{"error": {"errors": [{"domain": "calendar", "reason": "forbiddenForNonOrganizer"}]}}, {"error": "denied"}, [1], None])
def test_what_a_person_may_not_stays_a_refusal(world, said):
    send, core, up = world
    up.answers["/items/1"] = (403, said)
    assert post(send, written(str(uuid.uuid4()))).json()["reason"] == "provider_not_allowed"


def test_before_the_connections_are_read_nothing_is_refused_for_good(world, monkeypatch):
    send, core, up = world
    listed, rid = send.door.connections, str(uuid.uuid4())
    monkeypatch.setattr(send.door, "connections", type("Unread", (), {"get": lambda self, name: None, "current": lambda self: False})())
    assert post(send, written(rid)).json()["status"] == "failed"
    send.door.connections = listed
    assert post(send, written(rid)).json()["status"] == "ok"


def test_the_id_of_another_request_never_gets_its_answer(world):
    send, core, up = world
    rid = str(uuid.uuid4())
    assert post(send, written(rid)).json()["status"] == "ok"
    assert post(send, written(rid, item="2")).json() == {"v": 1, "request_id": rid, "status": "refused", "reason": "request_id_reused"}


def test_a_request_that_runs_already_is_told_to_wait(world):
    send, core, up = world
    rid = str(uuid.uuid4())
    send.door._in_flight.add(rid)
    got = post(send, written(rid)).json()
    assert (got["status"], got["reason"], got["retry_after"]) == ("failed", "in_progress", 5) and up.requests == []
    send.door._in_flight.discard(rid)
    assert post(send, written(rid)).json()["status"] == "ok"


def test_the_answers_kept_for_a_grant_go_when_it_ends(world):
    send, core, up = world
    rid = str(uuid.uuid4())
    post(send, written(rid))
    revoke(core)
    assert post(send, written()).json()["reason"] == "grant_inactive"
    assert send.door.kept.get(rid, "anything") is None


def test_a_store_that_fails_is_an_answer_and_no_fault(world, store):
    send, core, up = world
    store.fail = "transport"
    got = post(send, written())
    store.fail = None
    assert got.status_code == 200 and (got.json()["status"], got.json()["reason"]) == ("failed", "store_unavailable")


# ---- the Grant as the core keeps it

def test_every_page_of_a_grants_states_is_read_and_nothing_else(tmp_path):
    token, seen = tmp_path / "t", []
    token.write_text("core-token")
    node = {"id": GRANT, "by": PERSON, "at": "2026-11-24T00:00:00+00:00", "body": json.dumps({"kind": "Grant"})}
    pages = {None: {**node, "facts": [{"by": BROKER_ID, "body": {"kind": "grant", "state": "active", "at": "x"}},
                                      {"by": "core", "body": {"op": "node.create"}}], "facts_next": 7},
             "7": {**node, "facts": [{"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": "y"}}], "facts_next": None}}

    def answer(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json=pages[request.url.params.get("facts_before")])
    got, states = rr.CoreGrantSource("http://core.test:8000", str(token), transport=httpx.MockTransport(answer)).fetch(GRANT)
    assert got["body"] == {"kind": "Grant"} and [s["body"]["state"] for s in states] == ["active", "revoked"]
    assert seen == ["Bearer core-token"] * 2


def test_a_grant_whose_node_ended_is_not_there_whatever_its_states_say(tmp_path):
    token = tmp_path / "t"
    token.write_text("core-token")
    node = {"id": GRANT, "by": PERSON, "at": "2026-11-24T00:00:00+00:00", "body": {"kind": "Grant"}, "facts_next": None,
            "facts": [{"by": BROKER_ID, "body": {"kind": "grant", "state": "active", "at": "x"}}]}
    for more, there in (({}, True), ({"ended": "2026-11-25T00:00:00+00:00"}, False)):
        source = rr.CoreGrantSource("http://core.test:8000", str(token), transport=httpx.MockTransport(lambda request, more=more: httpx.Response(200, json=node | more)))
        assert (source.fetch(GRANT)[0] is not None) is there


# ---- the second signature (door/pq_sig.py): not looked at in `off`, binding when it is there in `accept`, needed in `require`

PQ_CASES = {
    "none": None,
    "good": lambda body: pq_header(body),
    "next_key": lambda body: pq_header(body, key=PQ_NEXT),
    "wrong_context": lambda body: pq_header(body, context=b"brain/request/v1"),
    "other_key": lambda body: pq_header(body, key=PQ_OTHER),
    "other_body": lambda body: pq_header(body + b" "),
    "short": lambda body: "mldsa65=AAAA",
    "not_base64url": lambda body: "mldsa65=!!!!",
    "wrong_prefix": lambda body: pq_header(body).replace("mldsa65=", "ed25519="),
}
PQ_OK = {"off": set(PQ_CASES), "accept": {"good", "next_key"}, "require": {"good", "next_key"}}   # with a key listed, `accept` needs the header too


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
@pytest.mark.parametrize("case", list(PQ_CASES))
def test_the_second_signature(world, mode, case):
    send, core, up = world
    send.door.pq_mode, send.door.pq_keys = mode, [PQ_NEXT.public_key(), PQ_KEY.public_key()]   # any listed key may verify
    assert (post(send, written(), pq=PQ_CASES[case]).status_code == 200) == (case in PQ_OK[mode])


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
def test_a_good_second_signature_never_saves_a_bad_first_one(world, mode):
    send, core, up = world
    send.door.pq_mode, send.door.pq_keys = mode, [PQ_KEY.public_key()]
    assert post(send, written(), key=Ed25519PrivateKey.generate(), pq=PQ_CASES["good"]).status_code == 401


def test_a_second_signature_with_no_key_listed_is_refused_in_accept(world):
    send, core, up = world
    send.door.pq_mode = "accept"
    assert post(send, written(), pq=PQ_CASES["good"]).status_code == 401
    assert post(send, written()).status_code == 200                    # no key listed and no header: the first signature alone


# ---- its settings

def test_a_part_of_the_settings_stops_the_start(broker):
    with pytest.raises(ValueError):
        assemble.door_from_env(broker, {"VEXA_BROKER_CORE_URL": "http://core:8000"})
    assert assemble.door_from_env(broker, {}) is None


@pytest.mark.parametrize("asked,second_keys,starts", [
    ("off", None, 0), ("accept", "one", 1), ("accept", "two", 2), ("require", "one", 1), ("require", None, None), ("accept", "private", None)])
def test_the_settings_of_the_second_signature(broker, tmp_path, asked, second_keys, starts):
    first, token = tmp_path / "core.pem", tmp_path / "core.token"
    first.write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    token.write_text("t")
    env = {"VEXA_BROKER_CORE_PUBLIC_KEY_FILE": str(first), "VEXA_BROKER_IDENTITY": BROKER_ID,
           "VEXA_BROKER_CORE_URL": "http://core:8000", "VEXA_BROKER_CORE_TOKEN_FILE": str(token)}
    if second_keys:
        second = tmp_path / "pq.pem"
        second.write_text({"one": pq_pem(PQ_KEY), "two": pq_pem(PQ_KEY, PQ_OTHER),
                           "private": "-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n"}[second_keys])
        env["VEXA_BROKER_CORE_PQ_PUBLIC_KEY_FILE"] = str(second)
    if starts is None:
        with pytest.raises(ValueError):
            assemble.door_from_env(broker, env, pq_mode=asked)
        return
    door = assemble.door_from_env(broker, env, pq_mode=asked)
    assert (door.pq_mode, len(door.pq_keys)) == (asked, starts)
