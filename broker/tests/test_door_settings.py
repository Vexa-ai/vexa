"""the door's settings. VEXA_BROKER_GMAIL_MAILBOXES is not required: unset means no
Gmail mailboxes, the door still builds and reads Connections, and a Gmail call is refused `undeclared_connection`.
Set but malformed, it stops the boot; set with no door, it is a partial set; an empty string is never read as no mailboxes."""
from __future__ import annotations

import base64
import dataclasses
import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vexa_broker import assemble
from vexa_broker.google import brain_gmail as g
from vexa_broker.connections import catalog as cx
from vexa_broker.calls import request as rr
from vexa_broker.broker import Broker

BROKER_ID = "55555555-5555-4555-8555-555555555555"
COLLECTION = "66666666-6666-4666-8666-666666666666"
NODE = "77777777-7777-4777-8777-777777777777"
PERSON = "11111111-1111-4111-8111-111111111111"
AUTO = "33333333-3333-4333-8333-333333333333"
FEED = {"kind": "Connection", "name": "example-feed", "host": "api.example.test", "auth": "person",
        "key_header": "X-API-Key", "grant_days": 365,
        "calls": {"item.get": {"method": "GET", "path": "/items/{item_id}", "args": ["item_id"], "money": False}}}


@pytest.fixture(autouse=True)
def _pinned(monkeypatch):
    monkeypatch.setattr(cx, "PINS", {**cx.PINS, "example-feed": {"host": "api.example.test", "key_header": "X-API-Key"}})


@pytest.fixture
def door_env(tmp_path):
    key = Ed25519PrivateKey.generate()
    pub = tmp_path / "core.pub"
    pub.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo))
    tok = tmp_path / "core-token"
    tok.write_text("t" * 40)
    env = {"VEXA_BROKER_CORE_PUBLIC_KEY_FILE": str(pub), "VEXA_BROKER_IDENTITY": BROKER_ID,
           "VEXA_BROKER_CORE_URL": "http://core.test:8000", "VEXA_BROKER_CORE_TOKEN_FILE": str(tok)}
    return env, key


def core(request: httpx.Request) -> httpx.Response:
    assert request.headers["Authorization"] == "Bearer " + "t" * 40
    if request.url.path == "/v1/walk":
        return httpx.Response(200, json={"results": [{"id": NODE, "depth": 1}]})
    if request.url.path == "/v1/node/" + NODE:
        return httpx.Response(200, json={"id": NODE, "body": FEED, "vouched": True})
    return httpx.Response(404)


def test_door_builds_and_reads_connections_with_no_gmail_mailboxes(settings, store, door_env):
    env, key = door_env
    assert "VEXA_BROKER_GMAIL_MAILBOXES" not in env
    broker = Broker(dataclasses.replace(settings, connections_collection=COLLECTION), store)
    door = assemble.door_from_env(broker, env)
    assert door is not None and door.boxes == {}
    door.connections._transport = httpx.MockTransport(core)
    assert door.connections.refresh() == ["example-feed"]

    req = {"v": 1, "request_id": str(uuid.uuid4()), "connection": "gmail-info", "call": "gmail.messages.get",
           "args": {"id": "m1"}, "as": PERSON, "grant": str(uuid.uuid4()), "run_as": AUTO,
           "cause": {"automation": AUTO, "rev": 1, "item": str(uuid.uuid4()), "depth": 1},
           "sent_at": datetime.now(timezone.utc).isoformat()}
    raw = json.dumps(req).encode()
    sig = "ed25519=" + base64.urlsafe_b64encode(key.sign(raw)).rstrip(b"=").decode()
    status, body = door.handle(raw, sig)
    assert body["status"] == "refused" and body["reason"] == "undeclared_connection"


@pytest.mark.parametrize("bad", ["not json", "{}", json.dumps([{"connection": "gmail-info"}])])
def test_malformed_gmail_mailboxes_stops_the_boot(broker, door_env, bad):
    env, _ = door_env
    with pytest.raises(ValueError):
        assemble.door_from_env(broker, {**env, "VEXA_BROKER_GMAIL_MAILBOXES": bad})


def test_gmail_mailboxes_without_the_door_is_a_partial_set(broker):
    with pytest.raises(ValueError):
        assemble.door_from_env(broker, {"VEXA_BROKER_GMAIL_MAILBOXES": "[]"})


def test_an_empty_string_is_not_read_as_no_mailboxes():
    with pytest.raises(ValueError):
        g.mailboxes("")
    assert g.mailboxes("[]") == {}
