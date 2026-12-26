"""Broker.v1 POST /request for the brain's Gmail connections, end to end in-process:
a signed request -> signature, shape and clock -> Grant from a fake core -> guarded call to the
recording fake Gmail -> answer kept (ok/refused) or not (failed)."""
from __future__ import annotations

import base64
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from vexa_broker import assemble
from vexa_broker.google import brain_gmail as g
from vexa_broker.calls import request as rr
from vexa_broker.app import create_app
from conftest import PQ_KEY, PQ_NEXT, PQ_OTHER, pq_header, pq_pem
from fake_gmail import FakeGmail

PERSON = "11111111-1111-4111-8111-111111111111"
READER = "22222222-2222-4222-8222-222222222222"
DRAFTER = "33333333-3333-4333-8333-333333333333"
GRANT_R = "44444444-4444-4444-8444-444444444441"
GRANT_D = "44444444-4444-4444-8444-444444444442"
BROKER_ID = "55555555-5555-4555-8555-555555555555"
BOXES = g.mailboxes(json.dumps([
    {"connection": "gmail-info", "mailbox": "info@example.test", "collection": "support"},
    {"connection": "gmail-operator", "mailbox": "owner@example.test", "collection": "owner-mail"}]))


class FakeCore:
    def __init__(self):
        self.grants, self.states, self.reads = {}, {}, 0

    def add(self, gid, calls, automation, connection="gmail-info", by=PERSON):
        at = datetime.now(timezone.utc) - timedelta(hours=1)
        self.grants[gid] = {"id": gid, "by": by, "at": at.isoformat(),
                            "body": {"kind": "Grant", "connection": connection, "person": PERSON,
                                     "automation": automation, "expires": (at + timedelta(days=90)).isoformat(),
                                     "calls": calls}}
        self.states[gid] = [{"by": BROKER_ID, "body": {"kind": "grant", "state": "active", "at": at.isoformat()}}]

    def fetch(self, gid):
        self.reads += 1
        return self.grants.get(gid), list(self.states.get(gid, []))


@pytest.fixture
def world(broker, store):
    key = Ed25519PrivateKey.generate()
    core, fake = FakeCore(), FakeGmail()
    clock = [time.time()]
    core.add(GRANT_R, ["gmail.history.list", "gmail.messages.list", "gmail.messages.get"], READER)
    core.add(GRANT_D, ["gmail.drafts.create"], DRAFTER)
    far = time.time() + 3600
    store.put(rr.credential_path(GRANT_R), {"value": {"access_token": "fake-access", "refresh_token": "r",
                                                       "scope": g.READ_SCOPE, "expires_at": far}})
    store.put(rr.credential_path(GRANT_D), {"value": {"access_token": "fake-access", "refresh_token": "r",
                                                       "scope": g.DRAFT_SCOPE, "expires_at": far}})
    kept = rr.KeptAnswers(broker, clock=lambda: clock[0])
    door = rr.Door(broker, core_public_key=key.public_key(), boxes=BOXES, broker_id=BROKER_ID, grants=core,
                   kept=kept, cap=g.DraftCap(), gmail_transport=fake.transport())
    client = TestClient(create_app(broker, routes="brain", door=door))

    def send_raw(body, sig_body=None, headers=None):
        sig = base64.urlsafe_b64encode(key.sign(sig_body or body)).rstrip(b"=").decode()
        return client.post("/request", content=body, headers={"Brain-Signature": "ed25519=" + sig, **(headers or {})})

    def send(call="gmail.messages.get", args=None, grant=GRANT_R, run_as=READER, connection="gmail-info",
             rid=None, sent_at=None, sign_with=None, raw=None, pq=None, **extra):
        req = {"v": 1, "request_id": rid or str(uuid.uuid4()), "connection": connection, "call": call,
               "args": {"id": "m1"} if args is None else args, "as": PERSON, "grant": grant, "run_as": run_as,
               "cause": {"automation": run_as, "rev": 1, "item": str(uuid.uuid4()), "depth": 1},
               "sent_at": sent_at or datetime.now(timezone.utc).isoformat(), **extra}
        body = raw if raw is not None else json.dumps(req, separators=(",", ":"), sort_keys=True).encode()
        send.last = body
        sig = base64.urlsafe_b64encode((sign_with or key).sign(body)).rstrip(b"=").decode()
        extra_headers = {"Brain-Signature-PQ": pq(body)} if pq else {}
        return client.post("/request", content=body, headers={"Brain-Signature": "ed25519=" + sig,
                                                              "Content-Type": "application/json", **extra_headers})
    send.raw, send.door, send.clock, send.client, send.key = send_raw, door, clock, client, key
    return send, core, fake


def test_a_signed_read_reaches_gmail_and_answers_ok(world):
    send, core, fake = world
    fake.add("m1", body="Hello")
    r = send()
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.json()["answer"]["body"] == "Hello" and r.json()["answer"]["auth"] == "pass"


def test_bad_signature_wrong_key_and_stale_clock_are_401(world):
    send, core, fake = world
    assert send(sign_with=Ed25519PrivateKey.generate()).status_code == 401
    old = (datetime.now(timezone.utc) - timedelta(seconds=61)).isoformat()
    assert send(sent_at=old).status_code == 401
    assert fake.requests == [] and core.reads == 0


def test_no_assertion_route_is_reachable_without_the_signature(world, broker):
    client = TestClient(create_app(broker, routes="brain"))
    assert client.post("/request", content=b"{}").status_code == 503          # no door configured: refuses


def test_extra_fields_and_cookie_args_are_400(world):
    send, core, fake = world
    assert send(url="https://evil.example").status_code == 400
    assert send(args={"session_id": "x"}).status_code == 400
    assert send(args={"id": {"nested": 1}}).status_code == 400


def test_kept_answer_is_returned_without_calling_again(world):
    send, core, fake = world
    fake.add("m1")
    rid = str(uuid.uuid4())
    a1 = send(rid=rid).json()
    n = len(fake.requests)
    a2 = send(rid=rid).json()
    assert a1 == a2 and len(fake.requests) == n


def test_failed_is_never_kept(world):
    send, core, fake = world
    fake.add("m1")
    rid = str(uuid.uuid4())
    fake.fail_next = 503
    assert send(rid=rid).json()["status"] == "failed"
    assert send(rid=rid).json()["status"] == "ok"


@pytest.mark.parametrize("kw,reason", [
    ({"connection": "gmail-other"}, "undeclared_connection"),
    ({"call": "gmail.messages.send", "args": {}}, "undeclared_call"),
    ({"run_as": DRAFTER}, "grant_run_as"),
    ({"connection": "gmail-operator"}, "grant_mismatch"),
    ({"grant": "44444444-4444-4444-8444-444444444449"}, "grant_missing"),
    ({"call": "gmail.drafts.create", "args": {"to": "a@example.test", "body": "b"}}, "grant_call"),
])
def test_refusals(world, kw, reason):
    send, core, fake = world
    r = send(**kw).json()
    assert r["status"] == "refused" and r["reason"] == reason
    assert fake.requests == []


def test_revoked_grant_refused(world):
    send, core, fake = world
    core.states[GRANT_R].insert(0, {"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": "2026-11-24T23:00:00Z"}})
    assert send().json()["reason"] == "grant_inactive"


def test_a_draft_through_the_door(world):
    send, core, fake = world
    r = send(call="gmail.drafts.create", args={"to": "customer@example.test", "subject": "Re", "body": "Answer"},
             grant=GRANT_D, run_as=DRAFTER).json()
    assert r["status"] == "ok" and r["answer"]["sent"] is False
    assert [(x["method"], x["path"]) for x in fake.requests] == [("POST", "/gmail/v1/users/me/drafts")]


def test_reader_credential_with_compose_scope_is_refused(world, store):
    send, core, fake = world
    store.put(rr.credential_path(GRANT_R), {"value": {"access_token": "fake-access", "refresh_token": "r",
                                                       "scope": g.DRAFT_SCOPE, "expires_at": time.time() + 3600}})
    assert send().json()["reason"] == "grant_scope"


def test_answers_carry_no_token(world):
    send, core, fake = world
    fake.add("m1")
    assert "fake-access" not in send().text


def test_core_grant_source_reads_all_pages_and_only_grant_states(tmp_path):
    tok = tmp_path / "t"
    tok.write_text("core-token")
    pages = {None: {"id": GRANT_R, "by": PERSON, "at": "2026-11-24T00:00:00+00:00", "body": json.dumps({"kind": "Grant"}),
                    "facts": [{"by": BROKER_ID, "body": {"kind": "grant", "state": "active", "at": "x"}},
                              {"by": "core", "body": {"op": "node.create"}}], "facts_next": 7},
             "7": {"id": GRANT_R, "by": PERSON, "at": "2026-11-24T00:00:00+00:00", "body": json.dumps({"kind": "Grant"}),
                   "facts": [{"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": "y"}}], "facts_next": None}}
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json=pages[request.url.params.get("facts_before")])
    src = rr.CoreGrantSource("http://core.test:8000", str(tok), transport=httpx.MockTransport(handler))
    node, states = src.fetch(GRANT_R)
    assert node["body"] == {"kind": "Grant"} and [s["body"]["state"] for s in states] == ["active", "revoked"]
    assert seen == ["Bearer core-token", "Bearer core-token"]


def test_partial_door_settings_stop_the_boot(broker):
    with pytest.raises(ValueError):
        assemble.door_from_env(broker, {"VEXA_BROKER_CORE_URL": "http://core:8000"})
    assert assemble.door_from_env(broker, {}) is None


def test_same_signature_twice_is_a_replay(world):
    send, core, fake = world
    fake.add("m1")
    assert send().status_code == 200
    body = send.last
    assert send.raw(body).status_code == 401          # Ed25519 is deterministic: same body, same signature


def test_reused_request_id_with_another_body_never_gets_the_kept_answer(world):
    send, core, fake = world
    fake.add("m1")
    fake.add("m2", body="secret two")
    rid = str(uuid.uuid4())
    assert send(rid=rid).json()["status"] == "ok"
    r = send(rid=rid, args={"id": "m2"}).json()
    assert r == {"v": 1, "request_id": rid, "status": "refused", "reason": "request_id_reused"}


def test_kept_answer_expires_after_24h(world):
    send, core, fake = world
    fake.add("m1")
    rid = str(uuid.uuid4())
    send(rid=rid)
    n = len(fake.requests)
    send.clock[0] += 24 * 3600 + 1
    send(rid=rid)
    assert len(fake.requests) > n


def test_a_duplicate_in_flight_is_failed_in_progress_and_not_kept(world):
    send, core, fake = world
    rid = str(uuid.uuid4())
    send.door._in_flight.add(rid)
    r = send(rid=rid, call="gmail.drafts.create", args={"to": "a@example.test", "body": "b"},
             grant=GRANT_D, run_as=DRAFTER).json()
    assert r["status"] == "failed" and r["reason"] == "in_progress" and r["retry_after"] == 5
    send.door._in_flight.discard(rid)
    r = send(rid=rid, call="gmail.drafts.create", args={"to": "a@example.test", "body": "b"},
             grant=GRANT_D, run_as=DRAFTER).json()
    assert r["status"] == "ok"


def test_store_failure_is_a_failed_answer_not_500(world, store):
    send, core, fake = world
    store.fail = "transport"
    r = send()
    assert r.status_code == 200 and r.json()["status"] == "failed" and r.json()["reason"] == "store_unavailable"
    store.fail = None


def test_body_cap_and_bad_json_constants(world):
    send, core, fake = world
    big = b"{" + b" " * (rr.MAX_BODY + 1) + b"}"
    assert send.raw(big).status_code == 413
    assert send(args={"id": "m1"}, raw=b'{"v": 1, "x": NaN}').status_code == 401


def test_request_path_variants_are_not_the_door(world):
    send, core, fake = world
    assert send.client.post("/request/", content=b"{}").status_code in (401, 404)


def test_revoked_grant_drops_its_kept_answers(world):
    send, core, fake = world
    fake.add("m1")
    rid = str(uuid.uuid4())
    send(rid=rid)
    core.states[GRANT_R].insert(0, {"by": PERSON, "body": {"kind": "grant", "state": "revoked", "at": "2026-11-24T23:00:00Z"}})
    assert send().json()["reason"] == "grant_inactive"
    assert send.door.kept.get(rid, "anything") is None


def test_gmail_401_marks_the_credential_for_refresh(world, store):
    send, core, fake = world
    fake.add("m1")
    fake.fail_next = 401
    assert send().json()["reason"] == "token_expired"
    assert store.get(rr.credential_path(GRANT_R)).data["value"]["expires_at"] == 0


# the ML-DSA half of the wire (pq_sig.py): the Ed25519 header is always required; Brain-Signature-PQ is ignored in `off`,
# optional but then binding in `accept`, mandatory in `require`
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
PQ_OK = {"off": set(PQ_CASES), "accept": {"good", "next_key"}, "require": {"good", "next_key"}}   # a key listed: accept needs the header too


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
@pytest.mark.parametrize("case", list(PQ_CASES))
def test_the_pq_half_of_the_request_wire(world, mode, case):
    send, core, fake = world
    send.door.pq_mode, send.door.pq_keys = mode, [PQ_NEXT.public_key(), PQ_KEY.public_key()]   # any listed key may verify
    fake.add("m1", body="Hello")
    assert (send(pq=PQ_CASES[case]).status_code == 200) == (case in PQ_OK[mode])


@pytest.mark.parametrize("mode", ["off", "accept", "require"])
def test_a_good_pq_half_never_rescues_a_bad_ed25519_half(world, mode):
    send, core, fake = world
    send.door.pq_mode, send.door.pq_keys = mode, [PQ_KEY.public_key()]
    assert send(sign_with=Ed25519PrivateKey.generate(), pq=PQ_CASES["good"]).status_code == 401


def test_a_pq_header_with_no_key_listed_is_refused_in_accept(world):
    send, core, fake = world
    send.door.pq_mode = "accept"
    assert send(pq=PQ_CASES["good"]).status_code == 401
    assert send().status_code == 200                                   # no key listed and no header: Ed25519 alone, as before


@pytest.mark.parametrize("over,mode,n_keys,boots", [
    ({}, "off", 0, True),
    ({"VEXA_PQ_MODE": "accept", "PQ": "one"}, "accept", 1, True),
    ({"VEXA_PQ_MODE": "accept", "PQ": "two"}, "accept", 2, True),
    ({"VEXA_PQ_MODE": "require", "PQ": "one"}, "require", 1, True),
    ({"VEXA_PQ_MODE": "require"}, "", 0, False),
    ({"VEXA_PQ_MODE": "accept", "PQ": "private"}, "", 0, False),
])
def test_door_from_env_reads_the_pq_settings(broker, tmp_path, over, mode, n_keys, boots):
    from cryptography.hazmat.primitives import serialization
    ed, token = tmp_path / "core.pem", tmp_path / "core.token"
    ed.write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    token.write_text("t")
    env = {"VEXA_BROKER_CORE_PUBLIC_KEY_FILE": str(ed), "VEXA_BROKER_IDENTITY": BROKER_ID,
           "VEXA_BROKER_CORE_URL": "http://core:8000", "VEXA_BROKER_CORE_TOKEN_FILE": str(token),
           **{k: v for k, v in over.items() if k != "PQ"}}
    if "PQ" in over:
        pem = tmp_path / "pq.pem"
        pem.write_text({"one": pq_pem(PQ_KEY), "two": pq_pem(PQ_KEY, PQ_OTHER),
                        "private": "-----BEGIN PRIVATE KEY-----\nAA==\n-----END PRIVATE KEY-----\n"}[over["PQ"]])
        env["VEXA_BROKER_CORE_PQ_PUBLIC_KEY_FILE"] = str(pem)
    pq_mode = env.pop("VEXA_PQ_MODE", "off")                          # settings.load read it; main passes settings.pq_mode
    if not boots:
        with pytest.raises(ValueError):
            assemble.door_from_env(broker, env, pq_mode=pq_mode)
        return
    door = assemble.door_from_env(broker, env, pq_mode=pq_mode)
    assert (door.pq_mode, len(door.pq_keys)) == (mode, n_keys)
