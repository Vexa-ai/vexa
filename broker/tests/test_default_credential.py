"""Which bot account an owner uses by default on a platform (role `bots`): set, clear, read, and clear only while it is that id."""
from dataclasses import replace

import pytest

PATH = "/api/internal/default-credential"

@pytest.fixture
def settings(settings, keys):
    """a deployment that gave the bot-account door its key"""
    return replace(settings, bots_key_file=keys["bots"])


def call(signed, body, *, role="bots"):
    return signed(role, "POST", PATH, body, actor="service")


def test_set_read_clear(signed):
    assert call(signed, {"action": "read", "owner": "user:42"}).json() == {"owner": "user:42", "defaults": {}}
    r = call(signed, {"action": "set", "owner": "user:42", "provider": "google", "id": "a" * 32})
    assert r.status_code == 200, r.text
    assert r.json()["defaults"] == {"google": "a" * 32}
    call(signed, {"action": "set", "owner": "user:42", "provider": "zoom", "id": "b" * 32})
    call(signed, {"action": "set", "owner": "user:42", "provider": "google", "id": "c" * 32})   # a new set replaces
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["defaults"] == {"google": "c" * 32, "zoom": "b" * 32}
    assert call(signed, {"action": "read", "owner": "user:7"}).json()["defaults"] == {}           # another owner: none
    call(signed, {"action": "clear", "owner": "user:42", "provider": "google"})
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["defaults"] == {"zoom": "b" * 32}
    call(signed, {"action": "clear", "owner": "user:42", "provider": "google"})                    # idempotent
    call(signed, {"action": "clear", "owner": "user:42", "provider": "zoom"})
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["defaults"] == {}


def test_bad_bodies_are_422(signed):
    for body in ({"action": "set", "owner": "user:42", "provider": "google"},              # set without id
                 {"action": "clear", "owner": "user:42"},                                    # clear without provider
                 {"action": "read", "owner": "user:42", "id": "a" * 32},                     # id outside set
                 {"action": "set", "owner": "User 42", "provider": "google", "id": "a"},     # owner pattern
                 {"action": "set", "owner": "user:42", "provider": "Google!", "id": "a"},    # provider pattern
                 {"action": "drop", "owner": "user:42"}):
        assert call(signed, body).status_code == 422, body


def test_clear_if_id_clears_only_that_id(signed):
    call(signed, {"action": "set", "owner": "user:42", "provider": "google", "id": "a" * 32})
    call(signed, {"action": "clear", "owner": "user:42", "provider": "google", "if_id": "b" * 32})
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["defaults"] == {"google": "a" * 32}
    call(signed, {"action": "clear", "owner": "user:42", "provider": "google", "if_id": "a" * 32})
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["defaults"] == {}
    assert call(signed, {"action": "read", "owner": "user:42", "if_id": "a" * 32}).status_code == 422
