"""The door built from its settings reads the Connections it may use, and refuses a call of any other."""
from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from vexa_broker import assemble
from vexa_broker.connections import catalog as cx
from vexa_broker.broker import Broker

BROKER_ID = "55555555-5555-4555-8555-555555555555"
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
        assert dict(request.url.params) == {"kind": "see", "dir": "out"}      # what it may use, and no Node is named
        return httpx.Response(200, json={"results": [{"id": NODE, "depth": 1}]})
    if request.url.path == "/v1/node/" + NODE:
        return httpx.Response(200, json={"id": NODE, "body": FEED, "vouched": True})
    return httpx.Response(404)


def test_the_door_reads_its_connections_and_refuses_a_call_of_another(settings, store, door_env):
    env, key = door_env
    broker = Broker(settings, store)
    door = assemble.door_from_env(broker, env)
    door.connections._transport = httpx.MockTransport(core)
    assert door.connections.refresh() == ["example-feed"]

    req = {"v": 1, "request_id": str(uuid.uuid4()), "connection": "example-other", "call": "item.get",
           "args": {"item_id": "1"}, "as": PERSON, "grant": str(uuid.uuid4()), "run_as": AUTO,
           "cause": {"automation": AUTO, "rev": 1, "item": str(uuid.uuid4()), "depth": 1},
           "sent_at": datetime.now(timezone.utc).isoformat()}
    raw = json.dumps(req).encode()
    sig = "ed25519=" + base64.urlsafe_b64encode(key.sign(raw)).rstrip(b"=").decode()
    body, _ = door.handle(raw, sig)
    assert body["status"] == "refused" and body["reason"] == "undeclared_connection"
