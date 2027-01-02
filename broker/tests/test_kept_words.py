"""How long a kept answer stays, and which request brings it back. The answer tried here is the words of a meeting, as if its pin kept
them: the image's own pin names them `unkept` (6d3e059d5e), so of that call no copy is made at all.

Each reading has a request_id of its own and is kept for 24 hours from that reading. The same id answers from the kept copy and
does not make the time longer; another id reads the service again. The two reads of a recap leave no copy at all, nor do a
link's secret and a seat's token. The rows are held here in the encrypted file itself."""
from __future__ import annotations

import sqlite3
import time
import uuid
from contextlib import closing
from types import SimpleNamespace

import pytest

from vexa_broker import main
from vexa_broker.calls.request import KEEP_SECONDS
from vexa_broker.connections import catalog as cx
from vexa_broker.store import StoreUnavailable
from vexa_broker.store.encrypted_file import LocalEncryptedStore
from test_declared_connection import world  # noqa: F401  (a fixture)
from test_meetings_calls import DELETED, READ, ask  # noqa: F401  (a fixture)

WORDS = {"id": 7, "status": "completed", "segments": [{"speaker": "Ann", "text": "the plan is a green door"}]}


class Kept:
    """The door over an encrypted file, a clock the test moves, and the rows the file holds."""

    def __init__(self, send, up, path):
        self.door, self.up, self.path, self.at = send.door, up, path, time.time()
        self.door.kept.clock = lambda: self.at
        self.up.answers[READ] = (200, WORDS)

    def rows(self, rid):
        with closing(sqlite3.connect(self.path)) as c:
            return [bytes(r[0]) for r in c.execute("SELECT ciphertext FROM secret_versions WHERE path=?", ("brain-answer-" + rid,))]


@pytest.fixture
def kept(world, broker, tmp_path, monkeypatch):  # noqa: F811
    path = tmp_path / "secrets.sqlite"
    monkeypatch.setattr(broker, "store", LocalEncryptedStore(path, b"k" * 32))
    pinned = cx.PINS["vexa-meetings"]
    monkeypatch.setitem(cx.PINS, "vexa-meetings", {**pinned, "unkept": [call for call in pinned["unkept"] if call != "transcript.by_id"]})
    return Kept(world[0], world[2], path)


@pytest.fixture
def read(kept, ask, world):  # noqa: F811
    """-> read the transcript under one request_id"""
    grant = "44444444-4444-4444-8444-444444444449"
    return lambda rid, call="transcript.by_id": world[0](call=call, args={"meeting_id": 7}, grant=grant, connection="vexa-meetings", rid=rid).json()


def test_a_repeat_is_answered_from_the_copy_and_does_not_make_it_last_longer(kept, read):
    rid, start = str(uuid.uuid4()), kept.at
    first = read(rid)
    assert first["answer"]["segments"] == WORDS["segments"]
    kept.at = start + KEEP_SECONDS - 1
    assert read(rid) == first and len(kept.up.requests) == 1
    kept.at = start + KEEP_SECONDS
    assert read(rid)["status"] == "ok" and len(kept.up.requests) == 2       # asked again: the copy no longer answers


def test_another_id_has_a_copy_and_a_time_of_its_own(kept, read):
    one, two, start = str(uuid.uuid4()), str(uuid.uuid4()), kept.at
    read(one)
    kept.at = start + 3600
    read(two)
    assert len(kept.up.requests) == 2
    kept.at = start + KEEP_SECONDS
    kept.door.kept.sweep()
    assert kept.rows(one) == [] and len(kept.rows(two)) == 1


def test_an_old_copy_is_deleted_from_the_file_by_the_next_request(kept, read):
    old = str(uuid.uuid4())
    read(old)
    held = kept.rows(old)[0]
    assert held in kept.path.read_bytes()
    kept.at += KEEP_SECONDS
    kept.door._swept = time.monotonic() - 601
    read(str(uuid.uuid4()))
    assert kept.rows(old) == [] and held not in kept.path.read_bytes()


def test_after_a_deletion_only_the_id_of_an_earlier_reading_has_the_words(kept, read):
    before, after = str(uuid.uuid4()), str(uuid.uuid4())
    words = read(before)
    kept.up.answers[READ] = (410, DELETED)
    assert read(after) == {"v": 1, "request_id": after, "status": "refused", "reason": "gone"}
    assert read(before) == words
    kept.at += KEEP_SECONDS
    assert read(before)["reason"] == "gone"


@pytest.mark.parametrize("call,fields", [("recap.words", {"status", "segments"}), ("recap.still_there", {"status"})])
@pytest.mark.parametrize("answered", [(200, WORDS), (410, DELETED)])
def test_no_answer_of_a_recap_read_is_stored_and_a_repeat_reads_again(kept, read, monkeypatch, call, fields, answered):
    monkeypatch.setattr(kept.door.b.store, "put", lambda path, data, **more: pytest.fail("written: " + path))
    kept.up.answers[READ] = answered
    rid = str(uuid.uuid4())
    got = read(rid, call)
    assert got["reason"] == "gone" if answered[0] == 410 else set(got["answer"]) == fields
    assert read(rid, call) == got and len(kept.up.requests) == 2
    kept.up.answers[READ] = (410, DELETED)
    assert read(rid, call)["reason"] == "gone"
    assert kept.rows(rid) == [] and b"green door" not in kept.path.read_bytes()


@pytest.mark.parametrize("call,path,answer", [
    ("call.link", "/calls/call-0123456789ab/link", {"room": "call-0123456789ab", "invite": "the-secret-of-a-link"}),
    ("call.join", "/calls/call-0123456789ab/join", {"room": "call-0123456789ab", "token": "the-secret-of-a-seat"})])
def test_a_link_s_secret_and_a_seat_s_token_are_never_stored(kept, ask, world, monkeypatch, call, path, answer):  # noqa: F811
    monkeypatch.setattr(kept.door.b.store, "put", lambda path, data, **more: pytest.fail("written: " + path))
    kept.up.answers[path] = (200, answer)
    rid = str(uuid.uuid4())
    got = world[0](call=call, args={"room": "call-0123456789ab"}, grant="44444444-4444-4444-8444-444444444449", connection="vexa-meetings", rid=rid)
    assert got.json()["answer"] == answer
    assert kept.rows(rid) == [] and b"the-secret-of" not in kept.path.read_bytes()


def test_an_old_copy_is_deleted_with_no_request_coming_in(kept, read, monkeypatch):
    loops = []
    monkeypatch.setattr(main, "_every", lambda every, steps: loops.append((every, steps)))
    kept.door.connect = SimpleNamespace(start=lambda every: None)
    main._start_followers(SimpleNamespace(state=SimpleNamespace()), kept.door, None)
    [(every, [(sweep, _)])] = loops
    rid = str(uuid.uuid4())
    read(rid)
    held, asked = kept.rows(rid)[0], len(kept.up.requests)
    kept.at += KEEP_SECONDS - 1
    sweep()
    assert every == 60 and kept.rows(rid) == [held]
    kept.at += 1
    sweep()
    assert kept.rows(rid) == [] and held not in kept.path.read_bytes() and len(kept.up.requests) == asked


@pytest.mark.parametrize("breaks", ["brain-answers-index", "brain-answer-"])
def test_a_write_that_breaks_off_leaves_no_row_the_sweep_does_not_find(kept, read, monkeypatch, breaks):
    store, put, rid = kept.door.b.store, kept.door.b.store.put, str(uuid.uuid4())

    def broken(path, data, **more):
        if path in (breaks, breaks + rid):
            if path != kept.door.kept.INDEX:
                put(path, data, **more)                          # the row was written, and its writer never heard so
            raise StoreUnavailable("transport")
        return put(path, data, **more)
    monkeypatch.setattr(store, "put", broken)
    assert read(rid)["status"] == "ok"
    monkeypatch.setattr(store, "put", put)
    assert len(kept.rows(rid)) == (breaks == "brain-answer-")
    kept.at += KEEP_SECONDS
    kept.door.kept.sweep()
    assert kept.rows(rid) == [] and kept.door.kept._index() == {}


def test_a_sweep_with_nothing_to_delete_writes_nothing(kept, read, monkeypatch):
    read(str(uuid.uuid4()))
    monkeypatch.setattr(kept.door.b.store, "put", lambda path, data, **more: pytest.fail("written: " + path))
    kept.door.kept.sweep()


@pytest.mark.parametrize("bad", [[], "recap.words", ["another.call"], ["recap.words", "recap.words"], [1]])
def test_the_list_of_unkept_calls_names_calls_of_its_own_pin(bad):
    pin = {**cx.load_pins()["vexa-meetings"], "unkept": bad}
    with pytest.raises(ValueError, match="bad unkept"):
        cx.read_pins({"contract": "connection_pins.v1", "connections": {"vexa-meetings": pin}})
