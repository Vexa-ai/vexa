"""A call's guests have no key: their three rows are forwarded without one, and nothing they claim goes with them."""
from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from conftest import FakeAuthorizer, FakeDownstream, FakeRedis
from vexa_gateway import create_app
from vexa_gateway.routing.routes import calls
from vexa_gateway.routing.routes.connect import AddressCap

ROOM = "call-0123456789ab"
DOORS = ("look", "guest", "choice")


def _client(**kw):
    down = FakeDownstream(body={"room": ROOM})
    return TestClient(create_app(FakeAuthorizer(), down, FakeRedis(), **kw)), down


@pytest.mark.parametrize("door", DOORS)
def test_a_guest_door_is_forwarded_without_a_key_or_a_claimed_identity(door):
    client, down = _client()
    r = client.post(f"/calls/{ROOM}/{door}", json={"invite": "s"},
                    headers={"x-api-key": "k", "cookie": "a=b", "x-user-id": "7", "x-internal-secret": "s"})
    assert r.status_code == 200, r.text
    assert down.last["url"] == f"http://meeting-api/calls/{ROOM}/{door}"
    assert json.loads(down.last["content"]) == {"invite": "s"}
    sent = {name.lower() for name in down.last["headers"]}
    assert not sent & {"x-api-key", "cookie", "authorization"}
    assert not any(name.startswith(("x-user-", "x-internal-", "x-vexa-")) for name in sent), sent


@pytest.mark.parametrize("room", ("call-1", "x", "call-0123456789AB", "call-0123456789ab%2F..%2Fx"))
def test_a_room_that_is_no_calls_room_goes_nowhere(room):
    client, down = _client()
    assert client.post(f"/calls/{room}/guest", json={}).status_code in (404, 422)
    assert down.last is None


def test_the_guests_calls_are_capped_and_a_signed_in_persons_rows_still_need_the_key():
    client, down = _client(call_guest_limiter=AddressCap(capacity=1, refill_per_sec=0))
    assert client.post(f"/calls/{ROOM}/look", json={"invite": "s"}).status_code == 200
    assert client.post(f"/calls/{ROOM}/look", json={"invite": "s"}).status_code == 429
    down.last = None
    assert client.post(f"/calls/{ROOM}/join", json={"invite": "s"}).status_code in (401, 403)
    assert down.last is None


def test_refusing_to_be_transcribed_is_counted_for_each_seat_apart(monkeypatch):
    monkeypatch.setattr(calls, "GUEST_BURST", 2)
    monkeypatch.setattr(calls, "GUEST_REFILL_PER_SEC", 0)
    client, _ = _client()
    choose = lambda room, seat="s": client.post(f"/calls/{room}/choice", json={"seat": seat, "transcribe": False}).status_code
    assert [client.post(f"/calls/{ROOM}/guest", json={"invite": "s"}).status_code for _ in range(3)] == [200, 200, 429]
    assert [choose(ROOM) for _ in range(3)] == [200, 200, 429]
    assert choose("call-ba9876543210") == 200
    assert choose(ROOM, "another person's") == 200


@pytest.mark.parametrize("body", (b"[]", b"no json", b"{}", b'{"seat": 5}', b'{"seat": ["s"]}', b"[" * 30000))
def test_choices_that_name_no_seat_are_counted_together(monkeypatch, body):
    monkeypatch.setattr(calls, "GUEST_BURST", 1)
    monkeypatch.setattr(calls, "GUEST_REFILL_PER_SEC", 0)
    client, _ = _client()
    assert client.post(f"/calls/{ROOM}/choice", content=body).status_code == 200
    assert client.post(f"/calls/{ROOM}/choice", json={}).status_code == 429
    assert client.post(f"/calls/{ROOM}/choice", content=b'{"seat": "\\ud800"}').status_code == 200
