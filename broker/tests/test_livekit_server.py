"""credential-broker.v1 /api/internal/livekit-server: switched off unless the deployment says on; then a person's LiveKit key goes
in, and only a listener's token for one room comes out."""
import base64
import hashlib
import hmac
import json
import time
from dataclasses import replace

import jsonschema
import pytest
from fastapi.testclient import TestClient

from vexa_broker import routes as route_table
from vexa_broker.door import assertion
from vexa_broker.app import create_app
from vexa_broker.broker import Broker
from vexa_broker.config_preflight import ConfigError
from vexa_broker.settings import load as load_settings
from conftest import golden, schema
from test_config import env_for

PATH = "/api/internal/livekit-server"
SECRET = "s" * 40
SAVE = {"action": "save", "owner": "user:42", "url": "wss://live.example.com", "api_key": "APIabc", "api_secret": SECRET}
SWITCH = "VEXA_CONNECTIONS_LIVEKIT_SERVERS"


@pytest.fixture
def settings(settings, keys):
    """a deployment that gave the bots door its key and switched LiveKit servers on"""
    return replace(settings, bots_key_file=keys["bots"], livekit_servers=True)


def call(signed, body, *, role="bots"):
    return signed(role, "POST", PATH, body, actor="user:42")


def claims_of(token, secret):
    head, body, signature = token.split(".")
    expected = hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4)) == expected
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


@pytest.mark.parametrize("routes", ["brain", "bots"])
def test_it_is_off_as_settings_stand_but_for_delete(settings, store, keys, routes):
    """the setting's default, the bots key given: save, read and listen are refused and nothing is kept; delete is taken, so an
    account's erasure never waits for the switch, and it destroys a server kept while the switch was on"""
    store.put("livekit/42", {"url": "wss://live.example.com", "api_key": "APIabc", "api_secret": SECRET, "saved_at": "x",
                             "owner": "user:42"})
    client = TestClient(create_app(Broker(replace(settings, livekit_servers=False), store), routes=routes))
    key = (keys["bots"] if isinstance(keys["bots"], bytes) else open(keys["bots"], "rb").read()).strip()
    for body in (SAVE, {"action": "read", "owner": "user:42"},
                 {"action": "listen", "owner": "user:42", "room": "r", "ttl_sec": 60}):
        answer = _send(client, key, body)
        assert answer.status_code == 403 and SECRET not in answer.text
    assert len(store.rows["livekit/42"]) == 1                                   # the refused save wrote nothing
    assert _send(client, key, {"action": "delete", "owner": "user:42"}).json() == {"server": None, "token": None}
    assert store.get("livekit/42") is None


def _send(client, key, body):
    raw = json.dumps(body).encode()
    head = assertion.sign(key, role="bots", actor="user:42", session="s", method="POST", path=PATH, body=raw)
    return client.post(PATH, content=raw, headers={assertion.HEADER: head, "Content-Type": "application/json"})


def test_the_setting_is_off_unless_it_says_on(tmp_path):
    base, keys = env_for(tmp_path)
    base["VEXA_CONNECTIONS_BOTS_KEY_FILE"] = keys["bots"]
    assert load_settings(base).livekit_servers is False
    assert load_settings({**base, SWITCH: "off"}).livekit_servers is False
    assert load_settings({**base, SWITCH: "on"}).livekit_servers is True
    with pytest.raises(ConfigError, match=SWITCH):
        load_settings({**base, SWITCH: "yes"})
    with pytest.raises(ConfigError, match=SWITCH):
        load_settings({k: v for k, v in {**base, SWITCH: "on"}.items() if k != "VEXA_CONNECTIONS_BOTS_KEY_FILE"})


@pytest.mark.parametrize("routes", ["brain", "bots"])
def test_it_is_one_more_route_behind_the_bots_key_alone(settings, store, routes):
    assert ("POST", PATH) in route_table.table(create_app(Broker(settings, store), routes=routes))
    assert ("POST", PATH) not in route_table.table(create_app(Broker(replace(settings, bots_key_file=""), store), routes="brain"))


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


def test_a_save_the_store_cannot_write_keeps_the_server_it_had(signed, store, monkeypatch):
    call(signed, SAVE)
    from vexa_broker.store import StoreUnavailable

    def down(*args, **kwargs):
        raise StoreUnavailable("transport")
    with monkeypatch.context() as m:
        m.setattr(store, "put", down)
        assert call(signed, {**SAVE, "api_key": "APInew", "api_secret": "n" * 40}).status_code == 503
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["server"]["api_key"] == "APIabc"
    token = call(signed, {"action": "listen", "owner": "user:42", "room": "r", "ttl_sec": 60}).json()["token"]
    claims_of(token, SECRET)


def test_a_save_whose_second_write_fails_answers_the_new_server(signed, store, monkeypatch):
    call(signed, SAVE)
    put, writes = store.put, []

    def second_down(path, data, **kw):
        writes.append(path)
        if len(writes) == 2:
            from vexa_broker.store import StoreUnavailable
            raise StoreUnavailable("transport")
        return put(path, data, **kw)
    monkeypatch.setattr(store, "put", second_down)
    answer = call(signed, {**SAVE, "api_key": "APInew", "api_secret": "n" * 40})
    monkeypatch.setattr(store, "put", put)
    assert answer.status_code == 200 and answer.json()["server"]["api_key"] == "APInew"
    assert call(signed, {"action": "read", "owner": "user:42"}).json()["server"]["api_key"] == "APInew"


def test_a_replaced_key_is_in_no_version_the_store_keeps(settings, keys, tmp_path):
    from vexa_broker.store import LocalEncryptedStore
    from vexa_broker.store.port import KEEP_VERSIONS
    real = LocalEncryptedStore(tmp_path / "secrets.sqlite", bytes(range(32)))
    client = TestClient(create_app(Broker(settings, real), routes="bots"))
    key = (keys["bots"] if isinstance(keys["bots"], bytes) else open(keys["bots"], "rb").read()).strip()
    assert _send(client, key, SAVE).status_code == 200
    assert _send(client, key, {**SAVE, "api_secret": "n" * 40}).status_code == 200
    latest = real.get("livekit/42")
    kept = [real.get("livekit/42", version=v) for v in range(1, latest.version + 1)]
    assert [r.data["api_secret"] for r in kept if r] == ["n" * 40] * KEEP_VERSIONS


@pytest.mark.parametrize("role", ["agent", "human", "sensors"])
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


def test_the_answers_conform_to_the_contract(signed):
    shapes = {k: v for k, v in schema().items() if k != "x-routes"}
    for name in ("save", "listen"):
        answer = call(signed, golden(f"LiveKitServerRequest.{name}.json"))
        assert answer.status_code == 200, answer.text
        jsonschema.validate(answer.json(), {"$ref": "#/$defs/LiveKitServerResponse", **shapes})
    jsonschema.validate(golden("LiveKitServerResponse.read.json"), {"$ref": "#/$defs/LiveKitServerResponse", **shapes})
