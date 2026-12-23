"""A bot's answer to a command it cannot carry out: kept for the sender, for an hour, for that meeting only."""
from __future__ import annotations

import asyncio
import json

import fakeredis
import pytest

from doubles.outputs.transcripts.signed_entry import admin_token, signed_fields, signed_xadd, token_for  # noqa: F401
from doubles.places import MEETINGS
from vexa_meeting_api.bots.commands.act_results import ACT_RESULT_TTL_SEC, ActResults, act_result_key
from vexa_meeting_api.outputs.transcripts import consume_segments
from vexa_meeting_api.outputs.transcripts.fakes import FakeRedisBus, InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcripts.ingest import CONSUMER_GROUP, STREAM_NAME, reclaim_segments

GOLDEN = MEETINGS / "shared" / "contracts" / "transcript.v1" / "golden"


def answer(meeting_id=1, action="screen_show", outcome="not_supported"):
    return {"type": "act_result", "meeting_id": meeting_id, "action": action, "outcome": outcome}


@pytest.fixture
async def client():
    c = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield c
    await c.aclose()


@pytest.fixture
def bus(client):
    return FakeRedisBus(client)


@pytest.fixture
def transcripts():
    s = InMemoryTranscriptStore()
    s.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij")   # meeting 1
    s.seed_meeting(user_id=8, platform="google_meet", native_meeting_id="xyz-wxyz-xyz")   # meeting 2
    return s


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


async def test_another_replica_reads_the_answer_the_stream_brought(transcripts, bus, client, admin_token):
    await signed_xadd(bus, answer())
    assert await consume_segments(transcripts, bus, act_results=ActResults(client)) == 0
    assert await ActResults(client).read(1, "screen_show") == "not_supported"
    assert (await client.xpending(STREAM_NAME, CONSUMER_GROUP))["pending"] == 0


async def test_an_answer_a_stopped_replica_left_is_kept_by_the_next_one(transcripts, bus, client, admin_token):
    await signed_xadd(bus, answer())
    await bus.read_segments(group=CONSUMER_GROUP, consumer="gone", stream=STREAM_NAME, count=10)
    await reclaim_segments(transcripts, bus, act_results=ActResults(client), consumer="next", min_idle_ms=0)
    assert await ActResults(client).read(1, "screen_show") == "not_supported"


async def test_an_answer_is_no_part_of_the_transcript(transcripts, bus, client, admin_token):
    live = client.pubsub()
    await live.subscribe("tc:meeting:1:mutable", "va:meeting:1:chat")
    for _ in range(2):
        await live.get_message(timeout=0.1)          # the two confirmations
    await signed_xadd(bus, answer())
    await consume_segments(transcripts, bus, act_results=ActResults(client))
    doc = await transcripts.get_transcript(7, "google_meet", "abc-defg-hij")
    assert not (doc or {}).get("segments")
    assert await client.keys("tc:*") == []
    assert await live.get_message(timeout=0.1) is None
    await live.aclose()


async def test_a_bot_answers_only_for_its_own_meeting(transcripts, bus, client, admin_token):
    results = ActResults(client)
    await signed_xadd(bus, answer(2), token=token_for(1))          # meeting 1's bot names meeting 2
    await bus._client.xadd(STREAM_NAME, {"payload": json.dumps(answer(2))})      # and nobody signed this one
    await consume_segments(transcripts, bus, act_results=results)
    assert await results.read(2, "screen_show") is None
    await signed_xadd(bus, answer(1))
    await consume_segments(transcripts, bus, act_results=results)
    assert await results.read(1, "screen_show") == "not_supported"
    assert await results.read(2, "screen_show") is None             # another person's meeting shows nothing


async def test_a_bot_that_never_answers_changes_nothing(transcripts, bus, client, admin_token):
    said = {"type": "transcription", "meeting_id": 1, "segments": [
        {"segment_id": "s1", "start": 0.0, "end": 1.0, "text": "hello", "completed": True}]}
    await signed_xadd(bus, said)
    results = ActResults(client)
    assert await consume_segments(transcripts, bus, act_results=results) == 1
    assert await results.read(1, "screen_show") is None
    assert await client.keys("acts:result:*") == []


async def test_a_store_that_fails_does_not_hold_up_the_words(transcripts, bus, admin_token):
    class Down:
        async def get(self, *a, **k):
            raise ConnectionError("down")
        set = delete = get

    said = {"type": "transcription", "meeting_id": 1, "segments": [
        {"segment_id": "s1", "start": 0.0, "end": 1.0, "text": "hello", "completed": True}]}
    await signed_xadd(bus, answer())
    await signed_xadd(bus, said)
    assert await consume_segments(transcripts, bus, act_results=ActResults(Down())) == 1


async def test_in_redis_an_answer_is_gone_after_its_time(client):
    await ActResults(client).keep(1, "chat_read", "not_supported")
    assert 0 < await client.ttl(act_result_key(1, "chat_read")) <= ACT_RESULT_TTL_SEC == 3600
    short = ActResults(client, ttl=1)
    await short.keep(1, "avatar_set", "not_supported")
    await client.pexpire(act_result_key(1, "avatar_set"), 1)
    await asyncio.sleep(0.02)
    assert await short.read(1, "avatar_set") is None


async def test_in_this_process_an_answer_is_gone_after_its_time():
    clock = Clock()
    results = ActResults(clock=clock)
    await results.keep(1, "chat_read", "not_supported")
    clock.now += ACT_RESULT_TTL_SEC - 1
    assert await results.read(1, "chat_read") == "not_supported"
    clock.now += 1
    assert await results.read(1, "chat_read") is None
    await results.keep(2, "chat_read", "not_supported")
    assert list(results._local) == [act_result_key(2, "chat_read")]     # the old one takes no room


@pytest.mark.parametrize("in_redis", [True, False])
async def test_an_earlier_answer_is_dropped_before_the_command_is_sent_again(client, in_redis):
    results = ActResults(client if in_redis else None)
    await results.keep(1, "screen_show", "not_supported")
    await results.keep(1, "screen_stop", "not_supported")
    await results.forget(1, "screen_show")
    assert await results.read(1, "screen_show") is None
    assert await results.read(1, "screen_stop") == "not_supported"


@pytest.mark.parametrize("action,outcome", [("screen_show", "done"), ("", "not_supported"),
                                            ("a:b", "not_supported"), ("x" * 65, "not_supported")])
async def test_an_answer_of_a_form_not_known_is_dropped(client, action, outcome):
    assert await ActResults(client).keep(1, action, outcome) is False
    assert await client.keys("*") == []


@pytest.mark.parametrize("example", sorted(GOLDEN.glob("ActResult.*.json")), ids=lambda p: p.name)
async def test_the_contracts_examples_are_kept(bus, client, admin_token, example):
    message = json.loads(example.read_text())
    await signed_xadd(bus, message)
    results = ActResults(client)
    await consume_segments(InMemoryTranscriptStore(), bus, act_results=results)
    assert await results.read(42, message["action"]) == "not_supported"
