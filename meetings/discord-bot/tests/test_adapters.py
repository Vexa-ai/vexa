"""Adapter-layer tests: transcript.v1 emission, lifecycle.v1 callbacks, acts.v1 ingress, all
offline, against fakes (no live redis/HTTP)."""

import asyncio
import hashlib
import hmac
import json
from pathlib import Path

import pytest

from discord_bot.adapters.acts_redis import ActsSource, acts_channel
from discord_bot.adapters.lifecycle_http import LifecycleSink
from discord_bot.adapters.transcript_redis import TRANSCRIPTION_STREAM, TranscriptSink, mutable_channel
from discord_bot import contracts
from discord_bot.contracts import conforms_lifecycle_event, conforms_transcript_segment


# ── transcript.v1 (redis stream + pub/sub) ────────────────────────────────────────────────────


class FakeRedisTranscriptClient:
    def __init__(self):
        self.xadds: list[tuple[str, dict]] = []
        self.published: list[tuple[str, str]] = []

    async def xadd(self, name, fields):
        self.xadds.append((name, fields))

    async def publish(self, channel, message):
        self.published.append((channel, message))


def _segment(**overrides) -> dict:
    seg = {
        "segment_id": "sess-1:discord:42:1500",
        "speaker": "Alice",
        "speaker_key": "discord:42",
        "text": "hello there",
        "start": 1.5,
        "end": 2.5,
        "completed": True,
    }
    seg.update(overrides)
    return seg


async def test_transcript_publish_conforms_to_transcript_v1():
    segment = _segment()
    conforms_transcript_segment(segment)  # the fixture itself must be contract-faithful


async def test_transcript_publish_xadds_the_durable_stream_envelope():
    client = FakeRedisTranscriptClient()
    sink = TranscriptSink(client, meeting_id=7, native_meeting_id="222222222222222222")
    segment = _segment()
    await sink.publish(segment)

    assert len(client.xadds) == 1
    stream, fields = client.xadds[0]
    assert stream == TRANSCRIPTION_STREAM
    payload = json.loads(fields["payload"])
    assert payload["type"] == "transcription"
    assert payload["meeting_id"] == 7
    assert payload["native_meeting_id"] == "222222222222222222"
    assert payload["segments"] == [segment]


async def test_a_stream_entry_is_signed_with_the_session_token():
    """The collector drops an entry it cannot tie to a session (stream_auth.py)."""
    client = FakeRedisTranscriptClient()
    await TranscriptSink(client, meeting_id=7, token="head.body.sig").publish(_segment())
    fields = client.xadds[0][1]
    expected = hmac.new(b"head.body.sig", fields["payload"].encode(), hashlib.sha256).hexdigest()
    assert (fields["auth"], fields["sig"]) == ("head.body", expected)


@pytest.mark.parametrize("action, act_id, shape", [
    ("speak", None, "ActResult"), ("chat_send", None, "ActResult"), ("chat_send", "r-1", "ChatSendResult"),
])
async def test_an_act_it_cannot_carry_out_is_one_signed_entry_the_contract_allows(action, act_id, shape):
    client = FakeRedisTranscriptClient()
    await TranscriptSink(client, meeting_id=7, token="head.body.sig").not_supported(action, act_id)
    (stream, fields), = client.xadds
    assert stream == TRANSCRIPTION_STREAM and fields["auth"] == "head.body" and client.published == []
    contracts._conforms(json.loads(fields["payload"]), contracts._TRANSCRIPT_SCHEMA, shape)


async def test_transcript_publish_also_publishes_the_live_mutable_channel():
    client = FakeRedisTranscriptClient()
    sink = TranscriptSink(client, meeting_id=7)
    segment = _segment()
    await sink.publish(segment)

    assert len(client.published) == 1
    channel, message = client.published[0]
    assert channel == mutable_channel(7) == "tc:meeting:7:mutable"
    msg = json.loads(message)
    assert msg == {"type": "transcript", "meeting": {"id": 7}, "segment": segment}


# ── lifecycle.v1 (HTTP callback, bounded retry, never raises) ────────────────────────────────


async def _until(true) -> None:
    async with asyncio.timeout(5):
        while not true():
            await asyncio.sleep(0)


class _MeetingApi:
    """Answers each POST with what `answer(status reported, number of the POST)` says; None is no connection."""

    def __init__(self, answer):
        self.posted: list[str] = []
        self.taken: list[str] = []
        self.pauses: list[float] = []
        self._answer = answer
        self.sink = LifecycleSink("http://x/callback", post=self._post, sleep=self._sleep, log=lambda _m: None)

    async def _post(self, _url, _headers, body):
        status = json.loads(body)["status"]
        self.posted.append(status)
        code = self._answer(status, len(self.posted))
        if code is None:
            raise ConnectionError("unreachable")
        if code == 200:
            self.taken.append(status)
        return code == 200, code

    async def _sleep(self, seconds):
        self.pauses.append(seconds)

    async def report(self, *statuses):
        for status in statuses:
            await self.sink.emit({"connection_id": "c", "status": status})


async def test_active_is_tried_until_it_is_taken_and_the_bot_does_not_wait():
    api = _MeetingApi(lambda _status, n: 200 if n > 40 else None)
    await api.report("active")
    assert api.taken == []
    await _until(lambda: api.taken)
    assert api.taken == ["active"] and len(api.posted) == 41
    assert api.pauses[:6] == [0.5, 1, 2, 4, 8, 10] and max(api.pauses) == 10


async def test_waiting_reports_arrive_in_order_and_a_refused_one_is_not_sent_again():
    api = _MeetingApi(lambda status, n: 503 if n == 1 else 409 if status == "joining" else 200)
    await api.report("joining", "active")
    await _until(lambda: api.taken)
    assert api.posted == ["joining", "joining", "active"]


async def test_the_end_is_sent_after_what_waits_and_nothing_after_it():
    away = True
    api = _MeetingApi(lambda _status, _n: None if away else 200)
    await api.report("joining", "active")
    await _until(lambda: api.posted)
    away = False
    await api.report("completed", "active")
    assert api.taken == ["joining", "active", "completed"]


async def test_the_end_waits_for_a_report_on_its_way():
    answer = asyncio.Event()
    arrived = []

    async def slow_post(_url, _headers, body):
        status = json.loads(body)["status"]
        if status == "active":
            await answer.wait()
        arrived.append(status)
        return True, 200

    sink = LifecycleSink("http://x/callback", post=slow_post)
    await sink.emit({"connection_id": "c", "status": "active"})
    await asyncio.sleep(0)
    end = asyncio.create_task(sink.emit({"connection_id": "c", "status": "completed"}))
    await asyncio.sleep(0)
    answer.set()
    await end
    assert arrived == ["active", "completed"]


async def test_an_older_report_that_fails_does_not_hold_back_the_end():
    api = _MeetingApi(lambda status, _n: 200 if status == "failed" else 500)
    await api.report("active", "failed")
    assert api.taken == ["failed"]


async def test_without_a_callback_address_nothing_is_tried():
    logs = []

    async def post(*_):
        raise AssertionError("posted")

    sink = LifecycleSink("", post=post, log=logs.append)
    await sink.emit({"connection_id": "c", "status": "active"})
    await sink.emit({"connection_id": "c", "status": "completed"})
    assert len(logs) == 2


async def test_lifecycle_emit_posts_the_event_verbatim():
    seen = []

    async def fake_post(url, headers, body):
        seen.append((url, headers, json.loads(body)))
        return True, 200

    event = {"connection_id": "sess-1", "status": "active", "timestamp": "2026-01-01T00:00:00Z"}
    conforms_lifecycle_event(event)
    sink = LifecycleSink("http://meeting-api/callback", token="h.p.s", post=fake_post)
    await sink.emit(event)
    await _until(lambda: seen)

    assert len(seen) == 1
    url, headers, body = seen[0]
    assert url == "http://meeting-api/callback"
    assert headers["content-type"] == "application/json"
    assert headers["authorization"] == "Bearer h.p.s"
    assert body == event


async def test_lifecycle_emit_retries_on_failure_then_succeeds():
    attempts = []

    async def flaky_post(url, headers, body):
        attempts.append(1)
        if len(attempts) < 3:
            return False, 503
        return True, 200

    sleeps = []

    async def fake_sleep(s):
        sleeps.append(s)

    sink = LifecycleSink("http://x/callback", post=flaky_post, retries=5, backoff_s=0.01, sleep=fake_sleep)
    await sink.emit({"connection_id": "c", "status": "completed"})
    assert len(attempts) == 3
    assert len(sleeps) == 2  # backoff only BETWEEN attempts


async def test_lifecycle_emit_gives_up_and_never_raises():
    async def always_fails(url, headers, body):
        raise ConnectionError("unreachable")

    async def fake_sleep(s):
        return None

    logs = []
    sink = LifecycleSink(
        "http://x/callback", post=always_fails, retries=2, backoff_s=0.0,
        sleep=fake_sleep, log=logs.append,
    )
    await sink.emit({"connection_id": "c", "status": "failed"})  # must not raise
    assert any("giving up" in m for m in logs)


# ── acts.v1 (redis pub/sub ingress) ───────────────────────────────────────────────────────────


class FakeActsClient:
    def __init__(self):
        self.channel = None
        self._handler = None

    async def subscribe(self, channel, handler):
        self.channel = channel
        self._handler = handler

    async def deliver(self, message: str):
        await self._handler(message)


async def test_acts_channel_naming():
    assert acts_channel(42) == "bot_commands:meeting:42"


async def test_acts_source_dispatches_a_leave_command():
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=42)
    received = []
    await source.subscribe(received.append)
    assert client.channel == "bot_commands:meeting:42"

    await client.deliver(json.dumps({"action": "leave"}))
    assert received == [{"action": "leave"}]


def _act_golden(name: str) -> dict:
    """An acts.v1 golden. meeting-api's tests hold what it publishes to the same file."""
    rel = Path("shared") / "contracts" / "acts.v1" / "golden" / f"{name}.json"
    return json.loads(next(p / rel for p in Path(__file__).resolve().parents if (p / rel).is_file()).read_text())


async def test_acts_source_dispatches_the_leave_meeting_api_sends():
    leave = _act_golden("Act.leave-meeting")
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=leave["meeting_id"])
    received = []
    await source.subscribe(received.append)
    await client.deliver(json.dumps(leave))
    assert received == [leave]


async def test_acts_source_ignores_unknown_action():
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=42)
    received = []
    await source.subscribe(received.append)

    await client.deliver(json.dumps({"action": "totally-made-up"}))
    assert received == []


async def test_acts_source_ignores_non_json_message():
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=42)
    received = []
    await source.subscribe(received.append)

    await client.deliver("not json{{{")
    assert received == []


async def test_acts_source_dispatches_reconfigure():
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=42)
    received = []
    await source.subscribe(received.append)

    await client.deliver(json.dumps({"action": "reconfigure", "language": "es"}))
    assert received == [{"action": "reconfigure", "language": "es"}]


async def test_acts_source_survives_a_raising_handler():
    client = FakeActsClient()
    source = ActsSource(client, meeting_id=42)

    async def bad_handler(act):
        raise RuntimeError("boom")

    await source.subscribe(bad_handler)
    await client.deliver(json.dumps({"action": "leave"}))  # must not raise out of deliver


class _ScriptedPubSub:
    """A redis pub/sub whose ``listen()`` plays one round per call: the messages of the round, then the
    error it ends with, or quiet until it is closed."""

    def __init__(self, *rounds):
        self._rounds = list(rounds)
        self.listens = 0

    async def subscribe(self, channel):
        self.channel = channel

    async def listen(self):
        self.listens += 1
        messages, fault = self._rounds.pop(0) if self._rounds else ([], None)
        for data in messages:
            yield {"type": "message", "data": data}
        if fault is not None:
            raise fault
        await asyncio.Event().wait()

    async def close(self):
        pass


class _ScriptedRedis:
    def __init__(self, pubsub):
        self._pubsub = pubsub

    def pubsub(self):
        return self._pubsub


async def _leave_heard_through(pubsub, monkeypatch) -> list:
    from discord_bot.adapters import acts_redis

    monkeypatch.setattr(acts_redis, "FIRST_RELISTEN_PAUSE_S", 0.01, raising=False)
    client = acts_redis.RedisPubSubClient(_ScriptedRedis(pubsub))
    received = []

    async def on_act(act):
        received.append(act)

    await ActsSource(client, meeting_id=42, log=lambda m: None).subscribe(on_act)
    try:
        await _until(lambda: received)
    finally:
        await client.close()
    return received


async def test_a_leave_is_heard_after_a_message_that_is_not_utf8(monkeypatch):
    leave = json.dumps({"action": "leave"}).encode()
    received = await _leave_heard_through(_ScriptedPubSub(([b"\xff", leave], None)), monkeypatch)
    assert received == [{"action": "leave"}]


async def test_a_leave_is_heard_after_redis_drops_the_listener(monkeypatch):
    leave = json.dumps({"action": "leave"}).encode()
    pubsub = _ScriptedPubSub(([], ConnectionError("Connection reset by peer")), ([leave], None))
    received = await _leave_heard_through(pubsub, monkeypatch)
    assert received == [{"action": "leave"}]
    assert pubsub.listens == 2
