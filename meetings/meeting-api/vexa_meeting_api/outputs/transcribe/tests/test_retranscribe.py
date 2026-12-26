"""Transcribing a finished meeting's recording again: the result replaces the transcript, or nothing changes."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from doubles.places import MEETINGS
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import transcription_run
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.transcribe import PreviousTranscripts, TranscribeFault, build_router, every_master_resolver, restore_transcript, transcribe_meeting
from vexa_meeting_api.outputs.transcribe import service

GOLDENS = MEETINGS / "shared" / "contracts" / "api.v1" / "golden"

OLD = [
    {"segment_id": "s1", "start": 0.0, "end": 2.0, "text": "old words", "speaker": "Ann", "source": "audio"},
    {"segment_id": "chat:1", "start": 1.0, "end": 1.0, "text": "a link", "source": "chat"},
]


def heard(*texts):
    return {"language": "en", "segments": [
        {"start": float(i), "end": i + 1.0, "text": t} for i, t in enumerate(texts)]}


class Stt:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), 0

    async def transcribe(self, audio, *, language=None):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if callable(answer):
            answer = await answer()
        if isinstance(answer, BaseException):
            raise answer
        return answer


async def one_master(meeting_id):
    yield 0.0, None, b"RIFF"


def seeded(segments=OLD, **kw):
    store = InMemoryTranscriptStore()
    kw.setdefault("status", "completed")
    return store, store.seed_meeting(
        user_id=7, platform="google_meet", native_meeting_id="abc", segments=segments, **kw)


async def run(store, mid, stt, *, user_id=7, replace=True, every_master=one_master, storage=None):
    async def first_master(meeting_id):
        return b"RIFF"

    return await transcribe_meeting(
        store=store, stt=stt, resolve_master=first_master, user_id=user_id, meeting_id=mid,
        every_master=every_master, replace=replace,
        versions=PreviousTranscripts(storage or InMemoryStorage(), store.deleting))


async def refused(store, mid, stt, **kw):
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, stt, **kw)
    return ei.value.kind


async def texts(store, mid):
    return [s["text"] for s in (await store.get_transcript_by_id(7, mid))["segments"]]


def record(store, mid):
    return store._meetings[mid]["data"][transcription_run.FIELD]


async def test_the_new_text_replaces_the_old_and_chat_stays():
    store, mid = seeded()

    async def while_running():
        assert "old words" in await texts(store, mid)
        assert record(store, mid)["state"] == "running"
        return heard("new words", "more")

    assert (await run(store, mid, Stt(while_running)))["segments_stored"] == 2
    assert sorted(await texts(store, mid)) == ["a link", "more", "new words"]
    assert (record(store, mid)["state"], record(store, mid)["segments"]) == ("done", 2)


@pytest.mark.parametrize("kw", [{"replace": False}, {"every_master": None}])
async def test_without_the_request_or_the_setting_a_transcript_is_refused_as_ever(kw):
    store, mid = seeded()
    stt = Stt(heard("new"))
    assert await refused(store, mid, stt, **kw) == "already_transcribed"
    assert stt.calls == 0 and transcription_run.FIELD not in store._meetings[mid]["data"]


async def test_with_the_setting_off_a_first_run_frees_the_meeting_and_is_not_counted():
    store, mid = seeded(segments=[])
    await run(store, mid, Stt(heard("new")), replace=False, every_master=None)
    assert (record(store, mid)["state"], record(store, mid)["recent"]) == ("done", [])


@pytest.mark.parametrize("answer, kind", [
    (heard(), "empty_result"),
    (heard("  "), "empty_result"),
    ({"text": "no segments key"}, "no_segments"),
    (TranscribeFault("provider_rejected", "no"), "provider_rejected"),
])
async def test_a_failed_or_empty_result_changes_nothing_and_says_so(answer, kind):
    store, mid = seeded()
    assert await refused(store, mid, Stt(answer)) == kind
    assert "old words" in await texts(store, mid)
    assert (record(store, mid)["state"], record(store, mid)["reason"]) == ("failed", kind)
    await run(store, mid, Stt(heard("new")))
    assert "new" in await texts(store, mid)


async def test_a_cancelled_run_leaves_the_text_and_frees_the_meeting():
    store, mid = seeded()
    task = asyncio.create_task(run(store, mid, Stt(lambda: asyncio.sleep(60))))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert record(store, mid)["reason"] == "interrupted" and "old words" in await texts(store, mid)


async def test_a_run_is_bounded_in_time(monkeypatch):
    monkeypatch.setattr(service, "TOTAL_SEC", 0.01)
    store, mid = seeded()
    assert await refused(store, mid, Stt(lambda: asyncio.sleep(60))) == "unavailable"
    assert "old words" in await texts(store, mid)


async def test_another_process_running_it_refuses_until_its_hold_expires():
    store, mid = seeded()
    held = await store.start_transcription_run(7, mid, lease_sec=600)
    assert await refused(store, mid, Stt(heard("new"))) == "already_running"

    past = datetime.now(timezone.utc) - timedelta(seconds=1)
    record(store, mid)["expires_at"] = past.isoformat()
    await run(store, mid, Stt(heard("new")))
    rows = (await store.speech_rows(mid))["rows"]
    assert await store.replace_transcript(mid, held["run_id"], [], replaced=rows, outcome={}) == "not_found"
    assert "new" in await texts(store, mid)


async def test_a_meeting_takes_a_bounded_number_of_runs_a_day():
    store, mid = seeded()
    for _ in range(transcription_run.MAX_RUNS):
        assert await refused(store, mid, Stt(heard())) == "empty_result"
    stt = Stt(heard("new"))
    assert await refused(store, mid, stt) == "too_many_runs" and stt.calls == 0
    yesterday = datetime.now(timezone.utc) - timedelta(hours=25)
    record(store, mid)["recent"] = [yesterday.isoformat()] * transcription_run.MAX_RUNS
    await run(store, mid, stt)
    assert len(record(store, mid)["recent"]) == 1


async def test_only_the_owner_and_only_after_the_meeting():
    store, mid = seeded()
    assert await refused(store, mid, Stt(heard("new")), user_id=8) == "not_found"
    store, mid = seeded(status="active")
    assert await refused(store, mid, Stt(heard("new"))) == "not_completed"


async def test_a_meeting_deleted_during_the_run_gets_nothing_written():
    store, mid = seeded()

    async def deleted():
        store._meetings[mid]["data"]["artifact_deletion"] = {"at": "now"}
        return heard("new")

    assert await refused(store, mid, Stt(deleted)) == "not_found"
    assert set(store._meetings[mid]["segments"]) == {"s1", "chat:1"}


async def test_live_segments_not_stored_yet_refuse_the_run():
    import fakeredis.aioredis

    from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

    store, mid = seeded()
    store._redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    await store._redis.hset(segments_hash_key(mid), "s9", "{}")
    started = await store.start_transcription_run(7, mid, lease_sec=60)
    assert started == {"refused": "unsaved"}


class Repo:
    def __init__(self, *recordings):
        self.recordings = list(recordings)

    async def get_recordings(self, meeting_id):
        return self.recordings


def recording(rid, started_ms, **kw):
    return {"id": rid, "created_at": "2026-06-20T09:00:00Z",
            "media_files": [{"type": "audio", "capture_started_at_ms": started_ms}], **kw}


async def test_every_recording_is_covered_in_order(monkeypatch):
    from vexa_meeting_api.outputs.recordings import finalize as recordings

    async def finalize(repo, storage, *, meeting_id, recording_id, media_type):
        return f"m/{recording_id}" if recording_id != 3 else None

    monkeypatch.setattr(recordings, "finalize_master", finalize)
    storage = InMemoryStorage()
    for rid in (1, 2):
        await storage.upload(f"m/{rid}", b"%d" % rid, content_type="audio/wav")
    store, mid = seeded()
    masters = every_master_resolver(Repo(recording(2, 100_000), recording(1, 40_000)), storage)
    await run(store, mid, Stt(heard("first"), heard("second")), every_master=masters)
    rows = [s for s in store._meetings[mid]["segments"].values() if s["source"] == "deferred"]
    assert [(s["text"], s["start"], s["end"]) for s in rows] == [("first", 40.0, 41.0), ("second", 100.0, 101.0)]

    # A recording that cannot be read, and a meeting with none, end with an answer and no change.
    for repo in (Repo(recording(1, 40_000), recording(3, 90_000)), Repo()):
        assert await refused(store, mid, Stt(heard("x")),
                             every_master=every_master_resolver(repo, storage)) == "no_recording"
    assert "second" in await texts(store, mid)


def test_the_route_replaces_only_with_both_settings_on(monkeypatch):
    store, mid = seeded()
    app = FastAPI()

    async def stt_for(user_id):
        return Stt(heard("new words"))

    app.include_router(build_router(store, stt_for, None, one_master, PreviousTranscripts(InMemoryStorage(), store.deleting)))
    client = TestClient(app)

    def post(features, body):
        monkeypatch.setenv("VEXA_FEATURES", features)
        return client.post(f"/meetings/{mid}/transcribe", json=body, headers={"x-user-id": "7"})

    assert post("recording_retranscribe", {"replace": True}).status_code == 403
    off = post("recording_transcribe", {"replace": True})
    assert (off.status_code, off.json()["detail"]["reason"]) == (409, "already_transcribed")
    both = "recording_transcribe,recording_retranscribe"
    assert post(both, {}).status_code == 409
    assert post(both, {"restore": True}).json()["detail"]["reason"] == "no_previous"
    assert post(both, {"replace": True}).json() == {"meeting_id": mid, "segments_stored": 1, "language": "en"}
    assert post("recording_transcribe", {"restore": True}).json()["detail"]["feature"] == "recording_retranscribe"
    assert post(both, {"restore": True, "replace": True}).status_code == 422
    assert post(both, {"restore": True}).json() == {"meeting_id": mid, "segments_stored": 1, "restored": True}


@pytest.mark.parametrize("golden", sorted(GOLDENS.glob("TranscribeRequest.*.json")), ids=lambda p: p.name)
def test_the_route_takes_every_body_the_contract_shows(golden, monkeypatch):
    monkeypatch.setenv("VEXA_FEATURES", "recording_transcribe,recording_retranscribe")
    store, mid = seeded()
    app = FastAPI()

    async def stt_for(user_id):
        return Stt(heard("new words"))

    app.include_router(build_router(store, stt_for, None, one_master, PreviousTranscripts(InMemoryStorage(), store.deleting)))
    answer = TestClient(app).post(f"/meetings/{mid}/transcribe", json=json.loads(golden.read_text()),
                                  headers={"x-user-id": "7"})
    expected = {"language": (409, "already_transcribed"), "replace": (200, None), "restore": (404, "no_previous")}
    status, reason = expected[golden.name.split(".")[1]]
    assert answer.status_code == status and (reason is None or answer.json()["detail"]["reason"] == reason)


# --- the replaced transcript: kept, put back, erased with the meeting ------------------------------------

async def restore(store, mid, storage, user_id=7):
    return await restore_transcript(
        store=store, versions=PreviousTranscripts(storage, store.deleting), user_id=user_id, meeting_id=mid)


async def test_the_replaced_text_is_kept_once_and_put_back():
    store, mid = seeded()
    before = (await store.speech_rows(mid))["rows"]
    storage = InMemoryStorage()
    await run(store, mid, Stt(heard("second")), storage=storage)
    assert len(storage.blobs) == 1
    await restore(store, mid, storage)
    assert (await store.speech_rows(mid))["rows"] == before
    assert record(store, mid)["restored"] is True
    await restore(store, mid, storage)
    assert sorted(await texts(store, mid)) == ["a link", "second"]
    await run(store, mid, Stt(heard("third")), storage=storage)
    assert len(storage.blobs) == 1
    await restore(store, mid, storage)
    assert "second" in await texts(store, mid)


async def test_two_quick_restores_lose_no_text():
    """The second change keeps its version after the first is stored and before the first tidies up."""
    store, mid = seeded()
    storage = InMemoryStorage()
    versions = PreviousTranscripts(storage, store.deleting)
    await run(store, mid, Stt(heard("second")), storage=storage)
    tidy, between = versions.drop, []

    async def drop(user_id, meeting_id, version):
        if not between:
            between.append(version)
            await restore(store, mid, storage)
        await tidy(user_id, meeting_id, version)

    versions.drop = drop
    await restore_transcript(store=store, versions=versions, user_id=7, meeting_id=mid)
    assert between and "second" in await texts(store, mid)
    await restore(store, mid, storage)
    assert "old words" in await texts(store, mid)


async def test_a_reader_with_since_is_told_what_was_withdrawn():
    store, mid = seeded()
    await run(store, mid, Stt(heard("new")))
    assert set(await store.retracted_segments(mid)) == {"s1"}


async def test_putting_back_is_the_owners_and_outside_the_daily_bound():
    store, mid = seeded()
    storage = InMemoryStorage()
    await run(store, mid, Stt(heard("new")), storage=storage)
    with pytest.raises(TranscribeFault) as ei:
        await restore(store, mid, storage, user_id=8)
    assert ei.value.kind == "not_found"
    for _ in range(transcription_run.MAX_RUNS + 1):
        await restore(store, mid, storage)
    assert len(record(store, mid)["recent"]) == 1
    await store.start_transcription_run(7, mid, lease_sec=600)
    with pytest.raises(TranscribeFault) as ei:
        await restore(store, mid, storage)
    assert ei.value.kind == "already_running"


class LosesWrites(InMemoryStorage):
    async def upload(self, key, data, *, content_type):
        await super().upload(key, data[:-1], content_type=content_type)


class RefusesWrites(InMemoryStorage):
    async def upload(self, key, data, *, content_type):
        raise ConnectionError("storage is down")


@pytest.mark.parametrize("storage", [LosesWrites(), RefusesWrites()])
async def test_a_text_that_cannot_be_kept_is_not_replaced(storage):
    store, mid = seeded()
    assert await refused(store, mid, Stt(heard("new")), storage=storage) == "not_kept"
    assert "old words" in await texts(store, mid) and "previous" not in record(store, mid)


async def test_a_row_written_between_the_copy_and_the_swap_refuses_it():
    store, mid = seeded()
    storage = InMemoryStorage()
    await run(store, mid, Stt(heard("second")), storage=storage)
    kept = set(storage.blobs)

    async def written_to():
        store._meetings[mid]["segments"]["late"] = {"segment_id": "late", "start": 9.0, "end": 9.5, "text": "late"}
        return heard("third")

    assert await refused(store, mid, Stt(written_to), storage=storage) == "changed"
    assert set(storage.blobs) == kept
    assert {"second", "late"} <= set(await texts(store, mid))
    await restore(store, mid, storage)
    assert "old words" in await texts(store, mid)


def app_over(store, storage):
    from vexa_meeting_api import create_app

    return TestClient(create_app(transcript_store=store, storage=storage))


async def test_deleting_the_meeting_deletes_the_kept_text():
    store, mid = seeded()
    storage = InMemoryStorage()
    await storage.upload(f"previous-transcripts/7/{mid}0/x.json", b"another meeting", content_type="x")
    await run(store, mid, Stt(heard("new")), storage=storage)
    assert len(storage.blobs) == 2
    assert app_over(store, storage).delete(f"/meetings/{mid}", headers={"x-user-id": "7"}).status_code == 204
    assert list(storage.blobs) == [f"previous-transcripts/7/{mid}0/x.json"]
    assert transcription_run.FIELD not in store._meetings[mid]["data"]


async def test_a_kept_text_that_cannot_be_deleted_keeps_the_deletion_open():
    class RefusesDeletes(InMemoryStorage):
        refuse = True

        async def delete(self, key):
            if self.refuse:
                raise ConnectionError("storage is down")
            await super().delete(key)

    store, mid = seeded()
    storage = RefusesDeletes()
    await run(store, mid, Stt(heard("new")), storage=storage)
    client = app_over(store, storage)
    with pytest.raises(ConnectionError):
        client.delete(f"/meetings/{mid}", headers={"x-user-id": "7"})
    assert store._meetings[mid]["data"]["artifact_deletion"]["state"] == "pending"
    storage.refuse = False
    assert client.delete(f"/meetings/{mid}", headers={"x-user-id": "7"}).status_code == 204
    assert not storage.blobs


async def test_a_meeting_deleted_during_the_run_leaves_no_kept_text():
    store, mid = seeded()
    storage = InMemoryStorage()

    async def deleted():
        await store.prepare_completed_artifact_deletion(7, mid)
        return heard("new")

    assert await refused(store, mid, Stt(deleted), storage=storage) == "not_found"
    assert not storage.blobs


ERASED = {"speakers_erased": [{"at": "2026-06-20T00:00:00Z", "segments": 1}]}


@pytest.mark.parametrize("segments", [OLD, []])
@pytest.mark.parametrize("replace", [True, False])
async def test_a_recording_with_an_erased_persons_voice_is_not_transcribed(segments, replace):
    store, mid = seeded(segments, data=dict(ERASED))
    stt = Stt(heard("their words again"))
    assert await refused(store, mid, stt, replace=replace) == "speaker_erased"
    assert stt.calls == 0


async def test_a_person_erased_while_the_recording_is_transcribed_does_not_come_back():
    store, mid = seeded([])

    async def erased_meanwhile():
        store._meetings[mid]["data"].update(ERASED)
        return heard("their words again")

    # Where transcribing again is switched on, the run holds the meeting and the erase is refused instead.
    assert await refused(store, mid, Stt(erased_meanwhile), replace=False, every_master=None) == "speaker_erased"
    assert await texts(store, mid) == []


async def test_the_earlier_transcript_can_be_put_back_after_an_erase():
    """It lost the same person's words, so nothing of theirs returns with it."""
    store, mid = seeded()
    storage = InMemoryStorage()
    await run(store, mid, Stt(heard("new words")), storage=storage)
    store._meetings[mid]["data"].update(ERASED)
    await restore_transcript(store=store, versions=PreviousTranscripts(storage, store.deleting),
                             user_id=7, meeting_id=mid)
    assert "old words" in await texts(store, mid)
