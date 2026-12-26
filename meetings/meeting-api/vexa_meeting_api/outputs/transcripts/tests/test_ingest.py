"""Segment-ingestion eval — stream → store → publish ``tc:meeting:{id}:mutable``, driven
deterministically by fakeredis (no background loop: the test calls ``ingest`` /
``consume_segments`` explicitly, like the runtime scheduler's ``tick()``).

Asserts:
  * one stream message's segments are persisted to the store and then READABLE through the
    sealed-api ``get_transcript`` path (round-trip: ingest ⇒ transcript);
  * a ``:mutable`` update is published on the EXACT channel the gateway ``/ws`` subscribes to
    (``tc:meeting:{id}:mutable``) with the bot's live payload shape;
  * malformed segments (missing segment_id / zero-length / inverted) are filtered;
  * ``consume_segments`` drains a fakeredis stream batch via XREADGROUP + XACK.
"""
from __future__ import annotations

import json

import fakeredis.aioredis
import pytest

from vexa_meeting_api.outputs.transcripts import consume_segments, ingest
from vexa_meeting_api.outputs.transcripts.fakes import FakeRedisBus, InMemoryTranscriptStore
from doubles.signed_entry import admin_token, signed_xadd  # noqa: E402,F401 — entries are signed as a bot signs them
from vexa_meeting_api.outputs.transcripts.stream_worker import STREAM_NAME
from vexa_meeting_api.outputs.transcripts.ingest import _mutable_channel


@pytest.fixture
def store():
    s = InMemoryTranscriptStore()
    s.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij")
    return s


@pytest.fixture
async def bus():
    client = fakeredis.aioredis.FakeRedis()
    b = FakeRedisBus(client)
    yield b
    await client.aclose()


def _message(meeting_id: int, segments: list[dict]) -> dict:
    """A decoded ``transcription_segments`` stream message (the ``payload`` field is the JSON)."""
    return {"payload": json.dumps({
        "type": "transcription", "meeting_id": str(meeting_id), "uid": "sess-1",
        "platform": "google_meet", "segments": segments,
    })}


def _retract_message(meeting_id: int, segment_ids: list) -> dict:
    """A decoded ``transcript_retract`` stream message (the bot withdrawing superseded drafts)."""
    return {"payload": json.dumps({
        "type": "transcript_retract", "meeting_id": str(meeting_id), "segment_ids": segment_ids,
    })}


async def test_ingest_retract_deletes_drafts_and_publishes(store, bus):
    # A turn: one confirmed segment + one still-pending draft.
    await ingest(store, bus, _message(1, [
        {"segment_id": "turn:1:0", "start": 1.0, "end": 2.0, "text": "keep me", "language": "en",
         "speaker": "Alice", "completed": True},
        {"segment_id": "turn:1:p0", "start": 2.0, "end": 3.0, "text": "stale draft", "language": "en",
         "speaker": "Speaker", "completed": False},
    ]))
    # The draft is superseded/over-extended → the bot retracts it.
    n = await ingest(store, bus, _retract_message(1, ["turn:1:p0"]))
    assert n == 0  # a retract persists no segments
    texts = [s["text"] for s in (await store.get_transcript(7, "google_meet", "abc-defg-hij"))["segments"]]
    assert "keep me" in texts        # the confirmed segment survives
    assert "stale draft" not in texts  # the retracted draft is gone from the durable store
    # a live retract was published on the mutable channel so the terminal drops it in place
    retracts = [json.loads(raw) for _ch, raw in bus.published if json.loads(raw).get("type") == "transcript_retract"]
    assert retracts and retracts[0]["segment_ids"] == ["turn:1:p0"]


async def test_ingest_persists_and_is_readable(store, bus):
    n = await ingest(store, bus, _message(1, [
        {"segment_id": "ch-0:1:a", "start": 1.0, "end": 2.5, "text": "Hello", "language": "en",
         "speaker": "Alice", "completed": True},
        {"segment_id": "ch-0:1:b", "start": 2.5, "end": 4.0, "text": "world", "language": "en",
         "speaker": "Alice", "completed": False},
    ]))
    assert n == 2
    # round-trip: the ingested segments are readable through the sealed-api transcript path
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    assert [s["text"] for s in doc["segments"]] == ["Hello", "world"]


async def test_ingest_publishes_mutable_on_gateway_channel(store, bus):
    await ingest(store, bus, _message(1, [
        {"segment_id": "ch-0:1:a", "start": 1.0, "end": 2.5, "text": "Hello", "language": "en",
         "speaker": "Alice", "completed": True},
    ]))
    assert len(bus.published) == 1
    channel, raw = bus.published[0]
    assert channel == _mutable_channel(1) == "tc:meeting:1:mutable"
    payload = json.loads(raw)
    # the bot's live-path shape the dashboard consumes
    assert payload["type"] == "transcript"
    # meeting carries the NATIVE id (+ platform) the collector resolved, so the agent-api live relay can
    # re-key numeric→native WITHOUT a user-scoped lookup (the no-live-transcripts cross-user fix).
    assert payload["meeting"] == {"id": 1, "native_id": "abc-defg-hij", "platform": "google_meet"}
    assert payload["speaker"] == "Alice"
    assert len(payload["confirmed"]) == 1 and payload["pending"] == []


async def test_ingest_filters_malformed_segments(store, bus):
    n = await ingest(store, bus, _message(1, [
        {"start": 1.0, "end": 2.0, "text": "no id"},                       # missing segment_id
        {"segment_id": "z", "start": 5.0, "end": 5.0, "text": "zero final",  # zero-length COMPLETED → drop
         "completed": True},
        {"segment_id": "ok", "start": 1.0, "end": 2.0, "text": "kept", "completed": True},
    ]))
    assert n == 1
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    assert [s["text"] for s in doc["segments"]] == ["kept"]


async def test_ingest_keeps_zero_length_pending_draft(store, bus):
    """A live DRAFT (completed=False) has no end yet — `start == end` is its placeholder. It MUST be
    ingested + published as `pending` (it's the live in-progress text the dashboard renders), unlike a
    zero-length COMPLETED segment which is garbage and dropped."""
    n = await ingest(store, bus, _message(1, [
        {"segment_id": "ch-0:1:draft", "start": 5.0, "end": 5.0, "text": "being spoken",
         "speaker": "Alice", "completed": False},
    ]))
    assert n == 1, "a zero-duration pending draft must be kept, not filtered"
    channel, raw = bus.published[-1]
    payload = json.loads(raw)
    assert payload["pending"] and payload["pending"][0]["text"] == "being spoken"
    assert payload["confirmed"] == []


async def test_ingest_keeps_zero_length_chat_segment(store, bus):
    """A `chat` segment (transcript.v1 Source) is a point-in-time event — start == end AND
    completed=True by contract — so the garbage-final filter must pass it, and the stored
    segment keeps its `source` marker so consumers can distinguish chat from speech."""
    n = await ingest(store, bus, _message(1, [
        {"segment_id": "s:chat:1", "start": 5.0, "end": 5.0, "text": "agenda is in the doc",
         "speaker": "Alice", "completed": True, "source": "chat"},
    ]))
    assert n == 1, "a zero-duration chat segment must be kept, not filtered as a garbage final"
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    seg = doc["segments"][0]
    assert seg["text"] == "agenda is in the doc" and seg["source"] == "chat"


async def test_ingest_corrects_inverted_timestamps(store, bus):
    await ingest(store, bus, _message(1, [
        {"segment_id": "inv", "start": 4.0, "end": 1.0, "text": "swapped", "completed": True},
    ]))
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    seg = doc["segments"][0]
    assert seg["start"] == 1.0 and seg["end"] == 4.0


async def test_ingest_ignores_non_segment_messages(store, bus):
    assert await ingest(store, bus, {"payload": json.dumps({"type": "session_start", "uid": "s"})}) == 0
    assert await ingest(store, bus, {}) == 0
    assert await ingest(store, bus, {"payload": "not-json{"}) == 0


async def test_an_answer_to_a_command_is_no_transcript_and_stops_nothing(store, bus):
    # The bot's answer to a command it cannot carry out (transcript.v1 ``ActResult``).
    await signed_xadd(bus, {"type": "act_result", "meeting_id": "1", "action": "screen_show",
                            "outcome": "not_supported"})
    await signed_xadd(bus, {"type": "transcription", "meeting_id": "1",
                            "segments": [{"segment_id": "a", "start": 0.0, "end": 1.0,
                                          "text": "one", "completed": True}]})
    assert await consume_segments(store, bus) == 1
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    assert [s["text"] for s in doc["segments"]] == ["one"]


async def test_consume_segments_drains_a_fakeredis_batch(store, bus):
    # enqueue two stream messages, then drain the batch via XREADGROUP + XACK
    await signed_xadd(bus, {"type": "transcription", "meeting_id": "1",
                                 "segments": [{"segment_id": "a", "start": 0.0, "end": 1.0,
                                               "text": "one", "completed": True}]})
    await signed_xadd(bus, {"type": "transcription", "meeting_id": "1",
                                 "segments": [{"segment_id": "b", "start": 1.0, "end": 2.0,
                                               "text": "two", "completed": True}]})
    total = await consume_segments(store, bus)
    assert total == 2
    doc = await store.get_transcript(7, "google_meet", "abc-defg-hij")
    assert {s["text"] for s in doc["segments"]} == {"one", "two"}
    # acked: a second drain reads nothing new
    assert await consume_segments(store, bus) == 0


@pytest.fixture(autouse=True)
def _signed_by_this_secret(admin_token):
    """The collector admits only session-signed entries; these tests sign with ``admin_token``."""


async def test_ingest_progress_reaches_the_feed_and_persists_nothing(store, bus):
    # The bot reports how far transcription is behind capture; the collector forwards it on the
    # row-scoped feed so the terminal can tell "you're silent" from "transcription is behind".
    n = await ingest(store, bus, {"payload": json.dumps({
        "type": "transcription_progress", "meeting_id": "1",
        "backlog_s": 42.5, "silence_s": 0.3, "finishing": False,
    })})
    assert n == 0
    entries = await bus._client.xrange("tc:meeting:1")
    payloads = [json.loads(f[b"payload"]) for _id, f in entries]
    assert payloads == [{"type": "progress", "backlog_s": 42.5, "silence_s": 0.3, "finishing": False}]
    assert (await store.get_transcript(7, "google_meet", "abc-defg-hij"))["segments"] == []
