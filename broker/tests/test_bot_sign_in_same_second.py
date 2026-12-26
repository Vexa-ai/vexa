"""Two sign-ins of one bot account in the same second are told apart: a bot started from the first never writes over the
profile of the second, and verified_at keeps its form."""
import base64
import re
from dataclasses import replace

import pytest

from vexa_broker.bots import accounts

BOTS = "/api/internal/bot-account"
ACCOUNT = "b" * 32
SPEC = {"owner": "user:42", "platform": "google", "display_name": "Notetaker", "created_by": "user:42"}


@pytest.fixture
def settings(settings, keys):
    return replace(settings, bots_key_file=keys["bots"])


def _files(mark):
    return [{"path": "Default/Cookies", "data": base64.b64encode(mark.encode()).decode()}]


def _bots(signed, body):
    return signed("bots", "POST", BOTS, body, actor="meeting-api")


def test_two_sign_ins_in_one_second_are_told_apart(signed, monkeypatch):
    monkeypatch.setattr(accounts, "_now", lambda: "2026-12-25T05:00:00Z")
    first = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("first"), "account": SPEC})
    second = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("second"), "account": SPEC})
    assert first.status_code == second.status_code == 200, second.text
    one, two = first.json()["accounts"][0]["verified_at"], second.json()["accounts"][0]["verified_at"]
    assert one != two and two > one and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", two)
    late = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("bot of the first"), "account": SPEC,
                          "if_verified_at": one})
    assert late.status_code == 412
    assert _bots(signed, {"action": "get", "id": ACCOUNT}).json()["files"] == _files("second")


def test_a_sign_in_in_a_later_second_is_stamped_now(signed, monkeypatch):
    clock = ["2026-12-25T05:00:00Z"]
    monkeypatch.setattr(accounts, "_now", lambda: clock[0])
    _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("first"), "account": SPEC})
    clock[0] = "2026-12-25T05:00:07Z"
    again = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("second"), "account": SPEC})
    assert again.json()["accounts"][0]["verified_at"] == "2026-12-25T05:00:07Z"


def test_a_read_answers_when_the_index_cannot_be_repaired(signed, store, monkeypatch):
    """the profile was written and its index write failed: a read answers the newer account and its files, and the
    repair of the index waits for the next write when the store will not take it now"""
    clock = ["2026-12-25T05:00:00Z"]
    monkeypatch.setattr(accounts, "_now", lambda: clock[0])
    _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("first"), "account": SPEC})
    index = store.rows[accounts.INDEX][-1]
    clock[0] = "2026-12-25T05:00:09Z"
    _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("second"), "account": SPEC})
    store.rows[accounts.INDEX].append(index)                 # the index as it stood before the second put
    put = store.put

    def index_down(path, data, **kw):
        if path == accounts.INDEX:
            from vexa_broker.store import StoreUnavailable
            raise StoreUnavailable("transport")
        return put(path, data, **kw)
    monkeypatch.setattr(store, "put", index_down)
    got = _bots(signed, {"action": "get", "id": ACCOUNT})
    assert got.status_code == 200, got.text
    assert got.json()["files"] == _files("second") and got.json()["accounts"][0]["verified_at"] == "2026-12-25T05:00:09Z"


def test_a_sign_in_whose_index_write_failed_still_counts(signed, store, monkeypatch):
    """sign-in A wrote its profile and its index write failed; sign-in B in the same second is stamped after A"""
    clock = ["2026-12-25T05:00:00Z"]
    monkeypatch.setattr(accounts, "_now", lambda: clock[0])
    _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("zero"), "account": SPEC})
    clock[0] = "2026-12-25T05:00:09Z"
    put = store.put

    def index_down(path, data, **kw):
        if path == accounts.INDEX:
            from vexa_broker.store import StoreUnavailable
            raise StoreUnavailable("transport")
        return put(path, data, **kw)
    monkeypatch.setattr(store, "put", index_down)
    assert _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("A"), "account": SPEC}).status_code == 503
    monkeypatch.setattr(store, "put", put)
    b = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("B"), "account": SPEC})
    assert b.status_code == 200 and b.json()["accounts"][0]["verified_at"] == "2026-12-25T05:00:10Z"
    late = _bots(signed, {"action": "put", "id": ACCOUNT, "files": _files("bot of A"), "account": SPEC,
                          "if_verified_at": "2026-12-25T05:00:09Z"})
    assert late.status_code == 412
