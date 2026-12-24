"""Each route that shows a meeting, a transcript or a recording writes one row, and a refused read writes none."""
from __future__ import annotations

import pytest

from vexa_meeting_api.machinery.read_log.tests.whole_app import (
    MEETING, NATIVE, OTHER, OWNER, PLATFORM, SAID, SPEAKER, STRANGER, World,
)

PAIR = f"{PLATFORM}/{NATIVE}"
SUBSCRIBE = {"json": {"meetings": [{"platform": PLATFORM, "native_meeting_id": NATIVE}]}}


@pytest.fixture(autouse=True)
def token_secret(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "s")


#: What a row calls the read -> (method, path, the rest of the request, whether it is of the recording).
READERS = {
    "transcript by id": ("transcript", "GET", f"/transcripts/by-id/{MEETING}", {}, False),
    "transcript by native id": ("transcript", "GET", f"/transcripts/{PAIR}", {}, False),
    "chat": ("chat", "GET", f"/bots/{PAIR}/chat", {}, False),
    "meeting": ("meeting", "GET", f"/meetings/{MEETING}", {}, False),
    "participants": ("participants", "GET", f"/meetings/{PAIR}/participants", {}, False),
    "export": ("export", "GET", f"/meetings/{MEETING}/export", {}, False),
    "live subscription": ("live", "POST", "/ws/authorize-subscribe", SUBSCRIBE, False),
    "listener": ("live", "GET", f"/transcripts/{PAIR}/signal?timeout_sec=1", {}, False),
    "recording": ("recording", "GET", "/recordings/{rec}", {}, True),
    "recording master": ("recording", "GET", "/recordings/{rec}/master", {}, True),
    "recording playlist": ("recording", "GET", "/recordings/{rec}/hls/playlist.m3u8", {}, True),
}


def _world(reader, **kw):
    if reader == "export":      # what can be exported: a meeting that ended, with a recording in one file
        kw |= {"status": "completed", "playlist": False}
    return World(**kw)


def _ask(world, reader, **kw):
    _, method, path, rest, _ = READERS[reader]
    return world.ask(method, path.replace("{rec}", str(world.recording)), **rest, **kw)


@pytest.mark.parametrize("reader", READERS)
def test_a_read_writes_one_row(reader):
    world = _world(reader)
    answer = _ask(world, reader)
    assert answer.status_code == 200, answer.text
    action, of_recording = READERS[reader][0], READERS[reader][4]
    assert world.written() == [(action, OWNER, MEETING, world.recording if of_recording else None)]


@pytest.mark.parametrize("reader", READERS)
def test_a_refused_read_writes_none_and_answers_as_without_the_log(reader):
    logged, without = World(), World(read_log=False)
    answers = [_ask(w, reader, user=STRANGER) for w in (logged, without)]
    assert logged.written() == []
    assert answers[0].status_code == answers[1].status_code
    if READERS[reader][0] == "live" and answers[0].status_code == 200:
        assert answers[0].json()["authorized"] == []
    else:
        assert answers[0].status_code == 404
    assert answers[0].json() == answers[1].json()


@pytest.mark.parametrize("reader", READERS)
def test_a_read_is_answered_the_same_with_the_log_off(reader):
    world = _world(reader, enabled=False)
    assert _ask(world, reader).status_code == 200
    assert world.written() == []


def test_a_search_writes_a_row_for_each_meeting_found_and_never_the_words():
    world = World()
    found = world.ask("GET", "/transcripts/search", params={"q": "budget"})
    assert found.status_code == 200 and found.json()["count"] == 2
    assert sorted(world.written()) == [("search", OWNER, MEETING, None), ("search", OWNER, OTHER, None)]
    assert "budget" not in str(world.rows.stored)


def test_a_search_that_finds_nothing_or_is_a_strangers_writes_none():
    world = World()
    assert world.ask("GET", "/transcripts/search", params={"q": "unspoken"}).status_code == 200
    assert world.ask("GET", "/transcripts/search", user=STRANGER, params={"q": "budget"}).status_code == 200
    assert world.written() == []


def test_a_share_link_writes_who_opened_it_and_never_the_link():
    world = World()
    token = world.ask("POST", f"/meetings/{MEETING}/share", json={}).json()["token"]
    assert world.written() == []
    assert world.ask("POST", "/transcripts/share/accept", user=STRANGER, json={"token": token}).status_code == 200
    assert world.written() == [("share_link", STRANGER, MEETING, None)]
    assert token.rpartition(".")[2] not in str(world.rows.stored)
    assert world.ask("POST", "/transcripts/share/accept", user=STRANGER, json={"token": "101.wrong"}).status_code >= 400
    assert len(world.written()) == 1


def test_a_recording_played_in_ranges_is_one_row():
    world = World()
    raw = world.ask("GET", f"/recordings/{world.recording}/master").json()["raw_url"]
    for part in ("bytes=0-3", "bytes=4-7", "bytes=0-"):
        assert world.ask("GET", raw, headers={"Range": part}).status_code == 206
    for name in ("playlist.m3u8", "init.mp4"):
        assert world.ask("GET", f"/recordings/{world.recording}/hls/{name}").status_code == 200
    assert world.written() == [("recording", OWNER, MEETING, world.recording)]


def test_a_live_subscription_asked_again_is_one_row():
    world = World()
    for _ in range(3):
        _ask(world, "live subscription")
    assert world.written() == [("live", OWNER, MEETING, None)]


def test_the_stream_of_a_persons_calls_is_one_row_for_each_call(monkeypatch):
    from vexa_meeting_api.outputs.link import events

    monkeypatch.setattr(events, "LINK_POLL_S", 0.01)
    world, cursor = World(), ""
    for _ in range(3):
        answer = world.ask("GET", "/link/events", params={"cursor": cursor, "timeout_sec": 1})
        assert answer.status_code == 200, answer.text
        cursor = answer.text.splitlines()[0].split(" ", 1)[1]
    assert sorted(world.written()) == [("live", OWNER, MEETING, None), ("live", OWNER, OTHER, None)]


def test_following_only_what_changed_is_one_row_and_whole_reads_are_one_each():
    world, url = World(), f"/transcripts/by-id/{MEETING}"
    world.ask("GET", url)
    world.ask("GET", url)
    whole = world.ask("GET", url, params={"since": "2020-01-01T00:00:00Z"}).json()
    assert whole["resynced"] is True and len(world.written()) == 3
    for _ in range(3):
        assert world.ask("GET", url, params={"since": whole["next_since"]}).json()["resynced"] is False
    assert world.written() == [("transcript", OWNER, MEETING, None)] * 4


def test_a_row_says_who_and_how_and_holds_no_text():
    world = World(keep_days=30)
    world.ask("GET", f"/transcripts/by-id/{MEETING}", headers={
        "x-user-credential-class": "key", "x-user-key-id": "31", "x-user-email": "ann@example.test",
        "x-api-key": "vxa_secret-key-value"})
    (row,) = world.rows.stored
    assert (row["credential"], row["key_id"], row["owner_id"], row["workspace_id"]) == ("key", 31, OWNER, "w1")
    assert (row["keep_until"] - row["read_at"]).days == 30
    for hidden in (SAID, SPEAKER, "ann@example.test", "vxa_", "secret-key"):
        assert hidden not in str(row)
