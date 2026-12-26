"""Taking one person's words out of a finished meeting: what goes, what stays and is named, and who is told."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import fakeredis.aioredis
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from doubles.places import MEETINGS
from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.errors import DuplicateMeeting
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.events.webhooks.speaker_erased import speaker_erased_envelope
from vexa_meeting_api.meeting.record.erase_speaker import EraseRefused, SpeakerErase
from vexa_meeting_api.meeting.record.projection import project_response_data
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.transcribe import PreviousTranscripts
from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key
from vexa_meeting_api.outputs.transcripts.fakes import FakeRedisBus, InMemoryTranscriptStore

OWNER, OTHER, MEETING = 7, 8, 41
H = {"x-user-id": str(OWNER)}
URL = f"/meetings/{MEETING}/speakers/erase"
VERSION = f"previous-transcripts/{OWNER}/{MEETING}/v1.json"
SEGMENTS = [
    {"segment_id": "a1", "start": 0, "end": 1, "text": "ann speaks", "speaker": "Ann", "source": "audio"},
    {"segment_id": "b1", "start": 1, "end": 2, "text": "bob speaks", "speaker": "Bob", "source": "audio"},
    {"segment_id": "chat:1", "start": 2, "end": 2, "text": "ann writes", "speaker": "Ann", "source": "chat"},
    {"segment_id": "x1", "start": 3, "end": 4, "text": "who was it", "speaker": None, "source": "audio"},
]
EARLIER = [{"segment_id": "old:a", "start": 0, "end": 1, "text": "ann once", "speaker": "Ann"},
           {"segment_id": "old:b", "start": 1, "end": 2, "text": "bob once", "speaker": "Bob"}]


def _data(**more) -> dict:
    return {
        "retained_context": {
            "participants": [{"participant_key": "p1", "display_name": "Ann"},
                             {"participant_key": "p2", "display_name": "Bob"}],
            "speaker_events": [{"participant_key": "p1", "at": 0}, {"participant_key": "p2", "at": 1}]},
        "participants": [{"name": "Ann"}, {"name": "Bob"}],
        "processed": {"views": [{"doc": {"notes": [
            {"id": "a1", "text": "of a1"}, {"id": "n2", "speaker": "Ann", "text": "said by"}, "a plain note"]}}]},
        "notes": "Ann was against it", "title": "Plan", "recordings": [{"id": 9001}],
        "transcription_run": {"id": "r1", "state": "done", "previous": {"id": "v1", "segments": 2}}, **more}


def _setup(*, status="completed", segments=SEGMENTS, redis=None, **data):
    store = InMemoryTranscriptStore(redis_client=redis) if redis is not None else InMemoryTranscriptStore()
    store.seed_meeting(meeting_id=MEETING, user_id=OWNER, platform="google_meet", native_meeting_id="room",
                       status=status, segments=segments, data=_data(**data))
    storage = InMemoryStorage()
    storage.blobs[VERSION] = json.dumps({"rows": EARLIER}).encode()
    return store, storage


def _rule(store, storage, *, redis=None, told=None, logged=None, **parts) -> SpeakerErase:
    def log(event, **fields):
        if logged is not None:
            logged.append((event, fields))
        return {}

    def announce(row, **what):
        if told is not None:
            told.append((row, what))

    return SpeakerErase(store, redis, log, versions=PreviousTranscripts(storage, store.deleting),
                        announce=announce, **parts)


async def _refused(rule, name="Ann", **kw) -> str:
    with pytest.raises(EraseRefused) as refused:
        await rule.erase(OWNER, MEETING, name, **kw)
    return refused.value.code


def _stored(store, storage) -> str:
    return repr(store._meetings[MEETING]) + repr(storage.blobs)


async def test_what_is_theirs_goes_and_what_may_be_is_named():
    store, storage = _setup()
    told, logged = [], []

    async def raw(user_id, meeting_id):
        return True

    answer = await _rule(store, storage, told=told, logged=logged, raw_capture=raw).erase(OWNER, MEETING, "Ann")

    assert answer == {
        "meeting_id": MEETING, "status": "erased", "people_with_this_name": 1,
        "removed": {"segments": 1, "chat_messages": 1, "earlier_transcript_segments": 1, "names": 2,
                    "speaker_events": 1, "processed_notes": 2},
        "still_there": {"recordings": [9001], "raw_capture": True, "segments_without_speaker": 1,
                        "earlier_segments_without_speaker": 0, "not_searched": ["title", "notes", "processed"]}}
    row = store._meetings[MEETING]
    assert set(row["segments"]) == {"b1", "x1"}
    assert [r["segment_id"] for r in json.loads(storage.blobs[VERSION])["rows"]] == ["old:b"]
    assert row["data"]["transcription_run"]["previous"] == {"id": "v1", "segments": 1}
    left = _stored(store, storage)
    assert "ann speaks" not in left and "ann writes" not in left and "ann once" not in left
    assert left.count("Ann") == 1, "only the free text that the answer names still has the name"
    assert [w["segment_ids"] for _, w in told] == [["a1", "chat:1", "old:a"]] and told[0][1]["segments"] == 3
    assert "Ann" not in repr(logged) and "Ann" not in repr(answer)


async def test_asked_twice_the_second_answer_says_nothing_was_left():
    store, storage = _setup()
    told = []
    rule = _rule(store, storage, told=told)
    await rule.erase(OWNER, MEETING, "Ann")
    before = _stored(store, storage)
    again = await rule.erase(OWNER, MEETING, "Ann")
    assert again["status"] == "nothing_left" and not any(again["removed"].values())
    assert _stored(store, storage) == before and len(told) == 1


async def test_a_name_nobody_has_changes_nothing():
    store, storage = _setup()
    before = _stored(store, storage)
    answer = await _rule(store, storage).erase(OWNER, MEETING, "ann")
    assert answer["status"] == "nothing_left" and answer["people_with_this_name"] == 0
    assert _stored(store, storage) == before


async def test_the_same_name_in_another_spelling_of_its_characters_is_the_same():
    store, storage = _setup(segments=[{**SEGMENTS[0], "speaker": "Zoe\u0308 "}])
    answer = await _rule(store, storage).erase(OWNER, MEETING, "Zo\u00eb")
    assert answer["removed"]["segments"] == 1


TWO_ANNS = {"participants": [{"participant_key": "p1", "display_name": "Ann"},
                             {"participant_key": "p3", "display_name": "Ann"}], "speaker_events": []}


async def test_two_people_with_one_name_are_erased_only_when_that_is_asked():
    store, storage = _setup(retained_context=TWO_ANNS)
    rule, before = _rule(store, storage), _stored(store, storage)
    assert await _refused(rule) == "ambiguous_speaker"
    assert _stored(store, storage) == before
    answer = await rule.erase(OWNER, MEETING, "Ann", all_with_this_name=True)
    assert answer["people_with_this_name"] == 2 and answer["removed"]["segments"] == 1


@pytest.mark.parametrize("roster", [None, {**TWO_ANNS, "participants": [], "truncated": True}])
async def test_without_a_whole_roster_the_number_of_people_is_unknown(roster):
    store, storage = _setup(retained_context=roster)
    assert (await _rule(store, storage).erase(OWNER, MEETING, "Ann"))["people_with_this_name"] is None


def _run(**more) -> dict:
    now = datetime.now(timezone.utc)
    return {"id": "r2", "state": "running", "started_at": (now - timedelta(minutes=30)).isoformat(),
            "expires_at": (now + timedelta(minutes=more.pop("minutes"))).isoformat(), **more}


@pytest.mark.parametrize("setup,code", [
    ({"status": "active"}, "not_completed"), ({"status": "scheduled"}, "not_completed"),
    ({"artifact_deletion": {"state": "completed"}}, "deleted"),
    ({"transcription_run": _run(minutes=24 * 60)}, "already_running")])
async def test_when_it_cannot_be_done_nothing_is_changed(setup, code):
    store, storage = _setup(**setup)
    before = _stored(store, storage)
    assert await _refused(_rule(store, storage)) == code
    assert _stored(store, storage) == before


async def test_a_run_whose_process_is_gone_cannot_write_afterwards():
    store, storage = _setup(transcription_run=_run(minutes=-5))
    await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    assert store._meetings[MEETING]["data"]["transcription_run"]["state"] == "failed"


async def test_a_transcript_put_in_place_meanwhile_is_not_passed_over():
    store, storage = _setup()

    class Meanwhile(InMemoryStorage):
        async def list(self, prefix):
            store._meetings[MEETING]["data"]["transcription_run"] = {"id": "r9", "state": "done"}
            return await super().list(prefix)

    other = Meanwhile()
    other.blobs = storage.blobs
    assert await _refused(_rule(store, other)) == "changed"
    assert "a1" in store._meetings[MEETING]["segments"]


async def test_a_storage_fault_leaves_the_transcript_and_the_next_call_does_the_rest():
    store, storage = _setup()

    class ReadsBackNothing(InMemoryStorage):
        async def upload(self, key, data, *, content_type):
            await super().upload(key, data, content_type=content_type)
            raise OSError("gone")

    broken = ReadsBackNothing()
    broken.blobs = storage.blobs
    assert await _refused(_rule(store, broken)) == "storage_unavailable"
    assert "a1" in store._meetings[MEETING]["segments"]
    assert (await _rule(store, storage).erase(OWNER, MEETING, "Ann"))["status"] == "erased"


async def test_words_taken_out_of_an_earlier_transcript_only_still_close_the_meeting():
    store, storage = _setup(segments=[SEGMENTS[1]])
    storage.blobs[VERSION] = json.dumps({"rows": EARLIER[1:], "speaker_erased": True}).encode()
    await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    assert await store.speaker_was_erased(MEETING)
    marks = store._meetings[MEETING]["data"]["speakers_erased"]
    await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    assert store._meetings[MEETING]["data"]["speakers_erased"] == marks


async def test_a_name_without_words_closes_the_meeting_too():
    """The recording still has the voice: a transcription would write down what was just refused."""
    store, storage = _setup(segments=[])
    storage.blobs[VERSION] = json.dumps({"rows": []}).encode()
    told = []
    answer = await _rule(store, storage, told=told).erase(OWNER, MEETING, "Ann")
    assert answer["status"] == "erased" and answer["removed"]["names"] == 2 and answer["removed"]["segments"] == 0
    assert await store.speaker_was_erased(MEETING) and told == []
    assert await store.start_transcription_run(OWNER, MEETING, lease_sec=60) == {"refused": "speaker_erased"}


async def test_the_name_leaves_the_untranscribed_times_and_what_a_0_10_row_holds():
    gap = {"start": 10.0, "end": 12.5, "absolute_start_time": "1970-01-01T00:00:10.000Z",
           "absolute_end_time": "1970-01-01T00:00:12.500Z", "reason": "stt_unavailable"}
    store, storage = _setup(
        transcript_gaps=[{**gap, "speaker": "Ann"}, {**gap, "speaker": "Bob"}, gap],
        chat_messages=[{"sender": "Ann", "text": "ann typed"}, {"sender": "Bob", "text": "bob typed"}],
        speaker_events=[{"event_type": "SPEAKER_START", "participant_name": "Ann"},
                        {"event_type": "SPEAKER_START", "participant_name": "Bob"}])
    answer = await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    data = store._meetings[MEETING]["data"]
    assert data["transcript_gaps"] == [gap, {**gap, "speaker": "Bob"}, gap]
    assert data["chat_messages"] == [{"sender": "Bob", "text": "bob typed"}]
    assert [e["participant_name"] for e in data["speaker_events"]] == ["Bob"]
    assert (answer["removed"]["names"], answer["removed"]["chat_messages"], answer["removed"]["speaker_events"]) == (3, 2, 2)
    assert _stored(store, storage).count("Ann") == 1, "only the free text that the answer names still has the name"


# ── the live copies ──────────────────────────────────────────────────────────────────────────────


async def test_live_copies_are_cleared_and_readers_are_told():
    redis = fakeredis.aioredis.FakeRedis()
    bus = FakeRedisBus(redis)
    store, storage = _setup(redis=redis)
    await redis.xadd(f"tc:meeting:{MEETING}", {"payload": "ann speaks"})
    await _rule(store, storage, redis=bus).erase(OWNER, MEETING, "Ann")
    assert not await redis.exists(f"tc:meeting:{MEETING}")
    assert {"a1", "chat:1", "old:a"} <= set(store._retracted[MEETING])
    channel, message = bus.published[-1][:2]
    message = json.loads(message) if isinstance(message, (str, bytes)) else message
    assert channel == f"tc:meeting:{MEETING}:mutable" and message["type"] == "transcript_retract"
    assert message["segment_ids"] == ["a1", "chat:1", "old:a"]


async def test_words_still_to_be_stored_are_waited_for():
    redis = fakeredis.aioredis.FakeRedis()
    store, storage = _setup(redis=redis)
    await redis.hset(segments_hash_key(MEETING), "a9", json.dumps({**SEGMENTS[0], "segment_id": "a9"}))
    assert await _refused(_rule(store, storage)) == "unsaved"
    assert "a1" in store._meetings[MEETING]["segments"]


async def test_a_live_copy_that_could_not_be_cleared_is_said_and_the_next_call_clears_it():
    store, storage = _setup()
    real, calls = store.forget_live_transcript, []

    async def fails_once(meeting_id, ids):
        calls.append(ids)
        if len(calls) == 1:
            raise OSError("redis is away")
        await real(meeting_id, ids)

    store.forget_live_transcript = fails_once
    rule = _rule(store, storage)
    assert await _refused(rule) == "live_copy_left"
    assert (await rule.erase(OWNER, MEETING, "Ann"))["status"] == "nothing_left" and len(calls) == 2


async def test_a_line_that_comes_late_is_not_stored():
    store, storage = _setup()
    await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    assert await store.transcript_erased(MEETING)
    assert await store.upsert_segments(MEETING, [SEGMENTS[0]]) is False
    assert "a1" not in store._meetings[MEETING]["segments"]


# ── the meeting afterwards ───────────────────────────────────────────────────────────────────────


async def test_an_import_over_it_is_refused():
    store, storage = _setup()
    await _rule(store, storage).erase(OWNER, MEETING, "Ann")
    at = datetime(2026, 6, 20, tzinfo=timezone.utc)
    done = await store.complete_transcript_import(OWNER, MEETING, segments=[], started_at=at, ended_at=at,
                                                  source="file", session_uid="u")
    assert done == {"error": "speaker_erased"}


async def test_a_bot_is_not_sent_back_into_it():
    repo = InMemoryMeetingRepo()
    row = await repo.create_meeting(user_id=OWNER, platform="google_meet", native_meeting_id="room",
                                    data={"speakers_erased": [{"at": "2026-06-20T00:00:00Z", "segments": 1}]})
    repo.set_status(row["id"], "completed")
    with pytest.raises(DuplicateMeeting):
        await repo.reopen_meeting(meeting_id=row["id"], user_id=OWNER)


def test_only_the_owner_sees_that_somebody_was_erased():
    data = {"title": "Plan", "speakers_erased": [{"at": "2026-06-20T00:00:00Z", "segments": 1}]}
    assert "speakers_erased" in project_response_data(data, viewer_is_owner=True)
    assert "speakers_erased" not in project_response_data(data, viewer_is_owner=False)
    assert "speakers_erased" not in clean_meeting_data(data)


# ── the route ────────────────────────────────────────────────────────────────────────────────────


def _client(store, storage, **parts) -> TestClient:
    return TestClient(create_app(transcript_store=store, storage=storage, **parts), raise_server_exceptions=False)


def test_the_owner_erases_and_the_transcript_no_longer_has_it():
    store, storage = _setup()
    client = _client(store, storage)
    r = client.post(URL, headers=H, json={"speaker": " Ann "})
    assert r.status_code == 200 and r.json()["removed"]["segments"] == 1
    assert r.json()["still_there"]["raw_capture"] is False
    text = client.get("/transcripts/google_meet/room", headers=H).text
    assert "bob speaks" in text and "ann speaks" not in text


@pytest.mark.parametrize("user,meeting", [(OTHER, MEETING), (OWNER, 999)])
def test_a_meeting_that_is_not_the_callers_is_not_found(user, meeting):
    store, storage = _setup()
    r = _client(store, storage).post(f"/meetings/{meeting}/speakers/erase", headers={"x-user-id": str(user)},
                                     json={"speaker": "Ann"})
    assert (r.status_code, r.json()) == (404, {"detail": "Meeting not found"})
    assert "a1" in store._meetings[MEETING]["segments"]


@pytest.mark.parametrize("body", [
    {}, {"speaker": ""}, {"speaker": "  "}, {"speaker": 5}, {"speaker": "Quill" * 200}, ["Quill"],
    {"speaker": "Quill", "all_with_this_name": "yes"}, {"speaker": "Quill", "speakers": ["Quill"]}, {"Quill": 1}])
def test_a_body_that_is_refused_is_not_repeated(body):
    store, storage = _setup()
    r = _client(store, storage).post(URL, headers=H, json=body)
    assert r.status_code == 422 and "Quill" not in r.text


@pytest.mark.parametrize("setup,status,code", [
    ({"status": "active"}, 409, "not_completed"), ({"artifact_deletion": {"state": "completed"}}, 410, "deleted"),
    ({"retained_context": TWO_ANNS}, 409, "ambiguous_speaker")])
def test_a_refusal_has_its_code_and_not_the_name(setup, status, code):
    store, storage = _setup(**setup)
    r = _client(store, storage).post(URL, headers=H, json={"speaker": "Ann"})
    assert (r.status_code, r.json()["code"]) == (status, code) and "Ann" not in r.text


def test_the_event_follows_its_contract_and_does_not_name_the_person():
    envelope = speaker_erased_envelope(
        {"id": MEETING, "platform": "google_meet", "native_meeting_id": "room", "user_id": OWNER, "data": _data()},
        segment_ids=["a1", "old:a"], segments=3)
    folder = MEETINGS / "shared" / "contracts" / "webhook.v1"
    schema = json.loads((folder / "webhook.schema.json").read_text())
    for part, name in ((envelope, "Envelope"), (envelope["data"], "SpeakerErasedData")):
        Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]}).validate(part)
    assert "Ann" not in json.dumps(envelope)
