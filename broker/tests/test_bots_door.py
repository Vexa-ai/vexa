"""The bot-account door is closed off from the rest: its key opens its two routes and nothing else, no other key opens them, it is
absent unless the deployment gives its key, and it can be the whole broker, with no brain."""
import json
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import write_keys
from test_config import env_for
from vexa_broker.door import assertion
from vexa_broker import main, routes as route_table
from vexa_broker.app import create_app
from vexa_broker.bots import PATHS
from vexa_broker.broker import Broker
from vexa_broker.config_preflight import ConfigError

SPEC = route_table.load()
LIST = {"action": "list", "owners": ["company"]}
READ = {"action": "read", "owner": "company"}
SERVER = {"action": "read", "owner": "user:42"}
BODY = dict(zip(PATHS, (LIST, READ, SERVER), strict=True))
OTHERS = sorted(route_table.pairs(route_table.served(SPEC, "brain")) - {("GET", "/health"), ("GET", "/ready")})


@pytest.fixture
def open_door(settings, store, keys, acme_pinned):
    """a brain's broker that was also given the bots key, with LiveKit servers switched on"""
    return TestClient(create_app(Broker(replace(settings, bots_key_file=keys["bots"], livekit_servers=True), store), routes="brain"))


def send(client, key: bytes, role, path, body=None, method="POST"):
    raw = json.dumps(body).encode() if body is not None else b""
    head = assertion.sign(key, role=role, actor="meeting-api", session="s", method=method, path=path, body=raw)
    return client.request(method, path, content=raw, headers={assertion.HEADER: head, "Content-Type": "application/json"},
                          follow_redirects=False)


def key(keys, role) -> bytes:
    return Path(keys[role]).read_bytes().strip()


@pytest.mark.parametrize("path", PATHS)
def test_the_bots_key_opens_its_routes(open_door, keys, path):
    assert send(open_door, key(keys, "bots"), "bots", path, BODY[path]).status_code == 200


@pytest.mark.parametrize("method,path", OTHERS, ids=lambda x: x)
def test_the_bots_key_opens_no_other_route(open_door, keys, method, path):
    """under its own role, and under every other role's name"""
    for spelled in ("0" * 32, "hk_" + "0" * 32):
        p = path
        while "{" in p:
            p = p[:p.index("{")] + spelled + p[p.index("}") + 1:]
        for role in ("bots", "agent", "human", "sensors"):
            r = send(open_door, key(keys, "bots"), role, p, {} if method == "POST" else None, method)
            assert r.status_code >= 400, (role, method, p)
            # a route that checks a signature of its own never reads this one; every other refuses it as unknown
            assert r.status_code == 401 or path in OWN_SIGNATURE, (role, method, p, r.status_code)


#: routes whose only credential is a signature or ticket in the call itself: with no core configured they answer 503, a hook 404
OWN_SIGNATURE = {"/request", "/bytes", "/stream", "/own", "/recap", "/held/list", "/held/secret", "/held/ticket", "/held/redeem", "/held/state",
                 "/hooks/{hook_id}"}


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("role", ["agent", "human", "sensors"])
def test_no_other_key_opens_it(open_door, keys, role, path):
    assert send(open_door, key(keys, role), role, path, BODY[path]).status_code == 401
    assert send(open_door, key(keys, role), "bots", path, BODY[path]).status_code == 401
    assert open_door.post(path, json=BODY[path]).status_code == 401


@pytest.mark.parametrize("path", PATHS)
def test_without_its_key_there_is_no_door(client, keys, path):
    assert send(client, key(keys, "bots"), "bots", path, BODY[path]).status_code == 401
    for role in ("human", "sensors"):
        assert send(client, key(keys, role), role, path, BODY[path]).status_code == 404


def bots_only(tmp_path, **over):
    keys = write_keys(tmp_path)
    (tmp_path / "store.key").write_text("ab" * 32)
    return {"VEXA_CONNECTIONS_ROUTES": "bots", "VEXA_CONNECTIONS_BOTS_KEY_FILE": keys["bots"],
            "VEXA_CONNECTIONS_STATE_DIR": str(tmp_path / "state"), "VEXA_CONNECTIONS_STORE_KEY_FILE": str(tmp_path / "store.key"),
            **over}, keys


def test_a_broker_of_bot_accounts_alone_needs_no_brain(tmp_path):
    env, keys = bots_only(tmp_path)
    app = main.build_app(env)
    assert route_table.table(app) == {("GET", "/health"), ("GET", "/ready"), *(("POST", p) for p in PATHS)}
    client = TestClient(app)
    assert client.get("/ready").status_code == 200
    assert send(client, key(keys, "bots"), "bots", PATHS[0], LIST).json() == {"accounts": [], "files": None}


def test_a_brains_broker_takes_the_door_by_its_key_alone(tmp_path):
    env, keys = env_for(tmp_path)
    assert not {("POST", p) for p in PATHS} & route_table.table(main.build_app(env))
    env["VEXA_CONNECTIONS_BOTS_KEY_FILE"] = keys["bots"]
    assert {("POST", p) for p in PATHS} <= route_table.table(main.build_app(env))


@pytest.mark.parametrize("role", ["agent", "human"])
def test_the_boot_refuses_another_roles_key_for_the_door(tmp_path, role):
    env, keys = env_for(tmp_path)
    env["VEXA_CONNECTIONS_BOTS_KEY_FILE"] = keys[role]
    with pytest.raises(ConfigError, match="VEXA_CONNECTIONS_BOTS_KEY_FILE holds another role's key"):
        main.build_app(env)
