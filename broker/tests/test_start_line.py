"""What the start line says of the store (broker.Broker.kept): how much is kept and under which key, and nothing of whose it is."""
from __future__ import annotations

import json
import sqlite3
import uuid

import pytest

from test_config import env_for
from vexa_broker import main
from vexa_broker.hooks.receive import record_path
from vexa_broker.settings import load

SECRET = "made-up-secret"
NOTHING = {"hooks": 0, "records": 0, "other_key": 0}


def given(tmp_path, profile):
    """the settings of a broker of that profile, each with the keys it needs"""
    env, keys = env_for(tmp_path, VEXA_CONNECTIONS_ROUTES=profile)
    if profile == "bots":
        env = {k: v for k, v in env.items() if k not in ("VEXA_CONNECTIONS_AGENT_KEY_FILE", "VEXA_CONNECTIONS_HUMAN_KEY_FILE",
                                                         "VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE")}
        env["VEXA_CONNECTIONS_BOTS_KEY_FILE"] = keys["bots"]
    return env


def keep(env, *, hooks=0, revoked=0, paths=()):
    settings = load(env)
    broker = main.Broker(settings, main.build_store(settings))
    for n in range(hooks + revoked):
        hook = uuid.uuid4().hex
        broker.put(record_path(hook), {"value": SECRET}, owner="ana")
        broker.sql("INSERT INTO hooks(id, actor, created, revoked) VALUES (?,?,?,?)", (hook, "ana", n, n >= hooks))
    for path in paths:
        broker.store.put(path, {"value": SECRET})
    return broker


def started(env, capsys):
    capsys.readouterr()
    main.build_app(env)
    [line] = [x for x in capsys.readouterr().out.splitlines() if '"broker_started"' in x]
    assert SECRET not in line and '"ana"' not in line
    return json.loads(line)["fields"]["kept"]


@pytest.mark.parametrize("profile", ["brain", "bots", "own"])
def test_every_profile_says_what_its_store_holds(tmp_path, capsys, profile):
    env = given(tmp_path, profile)
    assert started(env, capsys) == NOTHING
    keep(env, hooks=2, revoked=1, paths=["bot-index", "bot/1", "bot/1"])                 # a record written twice is one
    assert started(env, capsys) == {"hooks": 2, "records": 5, "other_key": 0}
    another = tmp_path / "another-store-key"
    another.write_text("f0" * 32)
    env["VEXA_CONNECTIONS_STORE_KEY_FILE"] = str(another)
    assert started(env, capsys) == {"hooks": 2, "records": 5, "other_key": 5}            # it starts, as ever, and says so


def test_the_store_was_lost_and_the_metadata_not(tmp_path):
    env = given(tmp_path, "brain")
    keep(env, hooks=1)
    (tmp_path / "state" / "secrets.sqlite").unlink()
    assert keep(env).kept() == {"hooks": 1, "records": 0, "other_key": 0}


def test_a_store_that_does_not_count(broker):
    assert not hasattr(broker.store, "count")
    assert broker.kept() == {"hooks": 0, "records": None, "other_key": None}


@pytest.mark.parametrize("file,statement", [("metadata.sqlite", "DROP TABLE hooks"), ("secrets.sqlite", "DROP TABLE secret_versions")])
def test_files_that_cannot_be_read_raise_nothing(tmp_path, file, statement):
    broker = keep(given(tmp_path, "brain"), hooks=1)
    c = sqlite3.connect(tmp_path / "state" / file)
    c.execute(statement)
    c.commit()
    c.close()
    assert broker.kept() == {"hooks": None, "records": None, "other_key": None}
