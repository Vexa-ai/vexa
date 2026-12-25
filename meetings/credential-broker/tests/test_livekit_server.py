"""credential-broker.v1 /api/internal/livekit-server: a person's LiveKit key goes in, and only a listener's token for one
room comes out."""
import base64
import hashlib
import hmac
import json
import time

import pytest

PATH = "/api/internal/livekit-server"
SECRET = "s" * 40
SAVE = {"action": "save", "owner": "user:42", "url": "wss://live.example.com", "api_key": "APIabc", "api_secret": SECRET}


def call(signed, body, *, role="bots"):
    return signed(role, "POST", PATH, body, actor="user:42")


def claims_of(token, secret):
    head, body, signature = token.split(".")
    expected = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)) == expected
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def test_a_saved_server_is_shown_without_its_secret(signed):
    saved = call(signed, SAVE)
    assert saved.status_code == 200, saved.text
    read = call(signed, {"action": "read", "owner": "user:42"})
    assert read.json()["server"].keys() == {"url", "api_key", "saved_at"}
    assert read.json()["server"]["url"] == "wss://live.example.com"
    assert SECRET not in saved.text + read.text


def test_a_listener_is_let_into_one_room_to_hear_and_nothing_else(signed):
    call(signed, SAVE)
    answer = call(signed, {"action": "listen", "owner": "user:42", "room": "Weekly sync", "ttl_sec": 600})
    claims = claims_of(answer.json()["token"], SECRET)
    assert claims["iss"] == "APIabc" and claims["name"] == "Vexa transcription"
    assert claims["video"] == {"room": "Weekly sync", "roomJoin": True, "canSubscribe": True,
                               "canPublish": False, "canPublishData": False}
    assert 0 < claims["exp"] - time.time() <= 600
    assert SECRET not in answer.text


def test_two_listeners_in_one_room_do_not_put_each_other_out(signed):
    call(signed, SAVE)
    asked = {"action": "listen", "owner": "user:42", "room": "Weekly sync", "ttl_sec": 600}
    first, second = (claims_of(call(signed, asked).json()["token"], SECRET)["sub"] for _ in range(2))
    assert first != second and first.startswith("vexa-transcription-") and second.startswith("vexa-transcription-")


def test_one_person_never_reaches_anothers_server(signed):
    call(signed, SAVE)
    for body in ({"action": "read", "owner": "user:7"},
                 {"action": "listen", "owner": "user:7", "room": "Weekly sync", "ttl_sec": 600}):
        assert call(signed, body).json() == {"server": None, "token": None}


def test_a_new_key_replaces_the_old_one_and_a_deleted_one_is_gone(signed, broker):
    call(signed, SAVE)
    call(signed, {**SAVE, "api_secret": "n" * 40})
    token = call(signed, {"action": "listen", "owner": "user:42", "room": "r", "ttl_sec": 60}).json()["token"]
    claims_of(token, "n" * 40)
    assert call(signed, {"action": "delete", "owner": "user:42"}).json() == {"server": None, "token": None}
    assert broker.get("livekit/42") is None
    assert call(signed, {"action": "delete", "owner": "user:42"}).status_code == 200      # again: nothing to do


@pytest.mark.parametrize("role", ["agent", "human", "git"])
def test_no_other_role_may_ask(signed, role):
    assert call(signed, {"action": "read", "owner": "user:42"}, role=role).status_code in (401, 403)


@pytest.mark.parametrize("body", [
    {**SAVE, "url": "ws://live.example.com"}, {**SAVE, "url": "wss://key:secret@live.example.com"},
    {**SAVE, "url": "wss://live.example.com/?token=x"}, {**SAVE, "owner": "company"}, {**SAVE, "api_secret": "short"},
    {k: v for k, v in SAVE.items() if k != "api_secret"}, {**SAVE, "room": "r"},
    {"action": "listen", "owner": "user:42", "room": "r"}, {"action": "listen", "owner": "user:42", "room": "r", "ttl_sec": 10**6},
    {"action": "listen", "owner": "user:42", "room": "a\nb", "ttl_sec": 60}, {"action": "read", "owner": "user:42", "room": "r"},
])
def test_what_does_not_fit_is_refused_without_repeating_it(signed, body):
    answer = call(signed, body)
    assert answer.status_code == 422
    assert SECRET not in answer.text
