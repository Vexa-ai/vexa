"""An entry that could not be checked or stored through a fault of this service is tried again."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import fakeredis
import pytest

from doubles.outputs.transcripts.signed_entry import SECRET, admin_token, signed_fields, signed_xadd  # noqa: F401
from vexa_meeting_api.outputs.transcripts import consume_segments, stream_worker
from vexa_meeting_api.outputs.transcripts.db_writer import db_writer_tick
from vexa_meeting_api.outputs.transcripts.fakes import FakeRedisBus, InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcripts.stream_worker import (
    CONSUMER_GROUP, STREAM_NAME, TokenSecretMissing, admitted, reclaim_segments,
)

MEETING = 1
FEED = f"tc:meeting:{MEETING}"
def later() -> datetime:
    """Five minutes from now."""
    return datetime.now(timezone.utc) + timedelta(minutes=5)


class Store(InMemoryTranscriptStore):
    """The stand-in store, whose Redis is away while ``down`` is set."""

    down = False

    async def append_segment(self, meeting_id, segment) -> None:
        if self.down:
            raise ConnectionError("redis is away")
        await super().append_segment(meeting_id, segment)


@pytest.fixture
def client():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


@pytest.fixture
def bus(client, admin_token):  # noqa: F811
    return FakeRedisBus(client)


@pytest.fixture
def store(client):
    return Store(client)


def said(text, segment_id="s1", completed=True, **more):
    return {"type": "transcription", "meeting_id": MEETING, "segments": [
        {"segment_id": segment_id, "start": 0.0, "end": 2.0, "text": text, "completed": completed, **more}]}


async def waiting(client) -> int:
    return (await client.xpending(STREAM_NAME, CONSUMER_GROUP))["pending"]


async def sweep(store, bus) -> int:
    return await reclaim_segments(store, bus, consumer="collector-live", min_idle_ms=0)


async def transcript(client, store) -> list:
    """The words as a reader has them once everything in flight is stored."""
    await db_writer_tick(client, store, now=later())
    return [s["text"] for s in store._meetings[MEETING]["segments"].values()]


def test_a_missing_key_is_a_fault_and_a_bad_entry_a_refusal(admin_token, monkeypatch):  # noqa: F811
    fields = signed_fields(said("words"))
    monkeypatch.delenv("MEETING_TOKEN_SECRET")
    with pytest.raises(TokenSecretMissing):
        admitted(fields)
    assert admitted({"payload": fields["payload"]}) is False


async def test_words_that_met_a_missing_key_are_stored_when_it_is_back(client, store, bus, monkeypatch):
    await signed_xadd(bus, said("words"))
    monkeypatch.delenv("MEETING_TOKEN_SECRET")
    assert await consume_segments(store, bus) == 0
    assert await sweep(store, bus) == 0
    assert await waiting(client) == 1
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    assert await sweep(store, bus) == 1
    assert await waiting(client) == 0
    assert await transcript(client, store) == ["words"]


async def test_words_that_met_a_store_that_was_away_are_stored_later(client, store, bus):
    await signed_xadd(bus, said("words"))
    store.down = True
    assert await consume_segments(store, bus) == 0
    store.down = False
    assert await sweep(store, bus) == 1
    assert await transcript(client, store) == ["words"]


async def test_one_entry_that_fails_does_not_hold_up_the_others(client, store, bus, monkeypatch):
    real = stream_worker.ingest

    async def ingest(store, redis, fields, **more):
        if "bad" in fields["payload"]:
            raise ConnectionError("away")
        return await real(store, redis, fields, **more)

    monkeypatch.setattr(stream_worker, "ingest", ingest)
    await signed_xadd(bus, said("bad", "s1"))
    await signed_xadd(bus, said("good", "s2"))
    assert await consume_segments(store, bus) == 1
    assert await waiting(client) == 1


async def test_an_entry_stored_but_not_acknowledged_is_not_stored_or_shown_twice(client, store, bus, monkeypatch):
    async def lost(**_):
        raise ConnectionError("away")

    await signed_xadd(bus, said("words"))
    with monkeypatch.context() as m:
        m.setattr(bus, "ack", lost)
        with pytest.raises(ConnectionError):
            await consume_segments(store, bus)
    assert await sweep(store, bus) == 0
    assert await client.xlen(FEED) == 1
    assert await waiting(client) == 0
    assert await transcript(client, store) == ["words"]


@pytest.mark.parametrize("flushed", [False, True])
async def test_a_late_entry_does_not_replace_a_newer_version(client, store, bus, flushed):
    await signed_xadd(bus, said("first"))
    store.down = True
    await consume_segments(store, bus)
    store.down = False
    await signed_xadd(bus, said("corrected"))
    assert await consume_segments(store, bus) == 1
    if flushed:
        await db_writer_tick(client, store, now=later())
    assert await sweep(store, bus) == 0
    assert await transcript(client, store) == ["corrected"]


async def test_a_late_finished_line_replaces_its_draft(client, store, bus):
    await signed_xadd(bus, said("wor", completed=False))
    await consume_segments(store, bus)
    store.down = True
    await signed_xadd(bus, said("words"))
    await consume_segments(store, bus)
    store.down = False
    assert await sweep(store, bus) == 1
    assert await transcript(client, store) == ["words"]


async def test_a_late_draft_does_not_come_back_beside_its_finished_line(client, store, bus):
    await signed_xadd(bus, said("wor", "draft-1", completed=False))
    store.down = True
    await consume_segments(store, bus)
    store.down = False
    await signed_xadd(bus, said("words", "final-1"))
    await consume_segments(store, bus)
    assert await sweep(store, bus) == 0
    assert await transcript(client, store) == ["words"]


async def test_a_withdrawn_segment_does_not_come_back(client, store, bus):
    await signed_xadd(bus, said("words"))
    store.down = True
    await consume_segments(store, bus)
    store.down = False
    await signed_xadd(bus, {"type": "transcript_retract", "meeting_id": MEETING, "segment_ids": ["s1"]})
    await consume_segments(store, bus)
    assert await sweep(store, bus) == 0
    assert await client.hgetall(f"meeting:{MEETING}:segments") == {}


async def test_a_late_withdrawal_leaves_the_words_stored_after_it(client, store, bus, monkeypatch):
    await signed_xadd(bus, {"type": "transcript_retract", "meeting_id": MEETING, "segment_ids": ["s1"]})
    with monkeypatch.context() as m:
        m.delenv("MEETING_TOKEN_SECRET")
        await consume_segments(store, bus)
    await signed_xadd(bus, said("words"))
    assert await consume_segments(store, bus) == 1
    await sweep(store, bus)
    assert await waiting(client) == 0
    assert await transcript(client, store) == ["words"]


async def test_a_retry_writes_nothing_a_charge_is_counted_from(client, store, bus):
    """Usage is counted from the meeting's row and its events. A retry touches the words in flight
    and the live feed, and asks nobody to transcribe again."""
    await signed_xadd(bus, said("words"))
    before = json.dumps({k: v for k, v in store._row_or_placeholder(MEETING).items() if k != "segments"})
    store.down = True
    await consume_segments(store, bus)
    store.down = False
    await sweep(store, bus)
    assert json.dumps({k: v for k, v in store._meetings[MEETING].items() if k != "segments"}) == before
    assert set(await client.keys("*")) == {STREAM_NAME, FEED, "active_meetings", f"meeting:{MEETING}:segments"}


async def test_an_entry_is_given_up_after_its_tries(client, store, bus, monkeypatch):
    monkeypatch.setattr(stream_worker, "MAX_DELIVERIES", 3)
    await signed_xadd(bus, said("words"))
    store.down = True
    await consume_segments(store, bus)
    await sweep(store, bus)
    assert await waiting(client) == 1
    await sweep(store, bus)
    assert await waiting(client) == 0


async def test_an_entry_is_given_up_after_its_time_but_stored_if_the_fault_is_over(client, store, bus, monkeypatch):
    for text, segment_id in (("one", "s1"), ("two", "s2")):
        await signed_xadd(bus, said(text, segment_id))
    store.down = True
    await consume_segments(store, bus)
    monkeypatch.setattr(stream_worker, "RETRY_FOR", timedelta(0))
    store.down = False
    assert await reclaim_segments(store, bus, consumer="collector-live", min_idle_ms=0) == 2
    store.down = True
    await signed_xadd(bus, said("three", "s3"))
    await consume_segments(store, bus)
    await sweep(store, bus)
    assert await waiting(client) == 0
    store.down = False
    assert await transcript(client, store) == ["one", "two"]


async def test_one_sweep_takes_in_more_than_one_batch(client, store, bus):
    for n in range(35):
        await signed_xadd(bus, said(f"line {n}", f"s{n}"))
    store.down = True
    for _ in range(4):
        await consume_segments(store, bus)
    assert await waiting(client) == 35
    store.down = False
    assert await sweep(store, bus) == 35
