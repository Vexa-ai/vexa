"""Bot accounts carried between two brokers' states, each with its own store key: there, and back with what changed meanwhile."""
import json

import pytest

from vexa_broker.bots import carry
from vexa_broker.store import LocalEncryptedStore

KEYS = {"a": "ab" * 32, "b": "cd" * 32}


def account(n, owner="user:1"):
    return {"id": f"{n:032x}", "owner": owner, "platform": "google", "display_name": f"Bot {n}", "state": "ok",
            "verified_at": "2026-12-01T00:00:00Z", "created_at": "2026-12-01T00:00:00Z", "created_by": "user:1",
            "updated_at": "2026-12-01T00:00:00Z"}


def fill(store, *numbers, default=None, mark="first"):
    rows = {a["id"]: a for a in map(account, numbers)}
    for i, a in rows.items():
        store.put("bot/" + i, {"account": a, "files": [{"path": "Default/Cookies", "data": mark}], "owner": a["owner"]})
    store.put("bot-index", {"accounts": rows})
    if default is not None:
        store.put("default/bots", {"defaults": {"user:1": {"google": f"{default:032x}"}}})


def seen(store):
    ids = carry.accounts(store)
    held = store.get("default/bots")
    return {i: (a, store.get("bot/" + i).data) for i, a in ids.items()}, (held.data if held else None)


@pytest.fixture
def two(tmp_path):
    """the stores of two brokers and the arguments that name them"""
    args = {}
    for n, key in KEYS.items():
        (tmp_path / n).mkdir()
        (tmp_path / f"{n}.key").write_text(key)
        args[n] = (str(tmp_path / n), str(tmp_path / f"{n}.key"))
    stores = {n: LocalEncryptedStore(tmp_path / n / "secrets.sqlite", bytes.fromhex(k)) for n, k in KEYS.items()}
    return stores, args


def run(args, source, target, *more):
    return carry.main(["--from-state", args[source][0], "--from-key", args[source][1],
                       "--to-state", args[target][0], "--to-key", args[target][1], *more])


def test_there_and_back(two, capsys):
    stores, args = two
    fill(stores["a"], 1, 2, default=1)
    before = seen(stores["a"])
    assert run(args, "a", "b") == 0 and seen(stores["b"]) == before == seen(stores["a"])

    fill(stores["b"], 2, 3, default=3, mark="signed in again")          # account 1 deleted, 2 changed, 3 new
    assert run(args, "b", "a") == 1 and seen(stores["a"]) == before      # never over existing accounts by itself
    assert run(args, "b", "a", "--replace") == 0
    assert seen(stores["a"]) == seen(stores["b"]) and stores["a"].get("bot/" + f"{1:032x}") is None
    out = "".join(capsys.readouterr())
    assert "signed in again" not in out and f"{2:032x}" not in out


def test_other_records_of_the_target_stay(two):
    stores, args = two
    fill(stores["a"], 1)
    stores["b"].put("hooks/hk_1", {"secret": "kept"})
    assert run(args, "a", "b") == 0
    assert stores["b"].get("hooks/hk_1").data == {"secret": "kept"}


def test_a_person_s_livekit_server_is_not_carried(two):
    stores, args = two
    fill(stores["a"], 1)
    stores["a"].put("livekit/42", {"url": "wss://live.example.com", "api_key": "APIabc", "api_secret": "s" * 40})
    assert run(args, "a", "b") == 0
    assert stores["b"].get("livekit/42") is None and stores["a"].get("livekit/42") is not None
    assert carry.carry(stores["a"], stores["b"], replace=True)["livekit_left"] == 1


def test_a_source_without_a_profile_or_with_another_key_writes_nothing(two, capsys):
    stores, args = two
    fill(stores["a"], 1, 2)
    stores["a"].delete("bot/" + f"{2:032x}")
    assert run(args, "a", "b") == 1 and seen(stores["b"]) == ({}, None)
    assert carry.main(["--from-state", args["a"][0], "--from-key", args["b"][1],
                       "--to-state", args["b"][0], "--to-key", args["b"][1]]) == 1
    assert carry.main(["--from-state", args["a"][0] + "/none", "--from-key", args["a"][1],
                       "--to-state", args["b"][0], "--to-key", args["b"][1]]) == 1
    assert json.dumps(KEYS["a"]) not in "".join(capsys.readouterr())


def test_a_source_without_accounts_empties_nothing(two, capsys):
    stores, args = two
    fill(stores["b"], 1, default=1)
    before = seen(stores["b"])
    assert run(args, "a", "b", "--replace") == 1
    assert "holds no bot accounts" in capsys.readouterr().err and seen(stores["b"]) == before


def test_a_wrong_key_for_a_target_that_holds_other_records_is_refused(two, capsys):
    """The usual target of a merge: a broker with connections and no bot account yet."""
    stores, args = two
    fill(stores["a"], 1)
    stores["b"].put("grants/g1", {"value": "v"})
    wrong = {**args, "b": (args["b"][0], args["a"][1])}
    assert run(wrong, "a", "b") == 1
    assert "another store key" in capsys.readouterr().err and carry.accounts(stores["b"]) == {}
    assert run(args, "a", "b") == 0
    assert seen(stores["b"]) == seen(stores["a"]) and stores["b"].get("grants/g1").data == {"value": "v"}


def test_a_run_that_stopped_after_the_index_is_ended_by_the_next(two):
    stores, args = two
    fill(stores["a"], 1)
    stores["b"].put("bot/" + f"{7:032x}", {"left": "behind"})
    assert run(args, "a", "b") == 0
    assert stores["b"].paths("bot") == ["bot/" + f"{1:032x}"]
