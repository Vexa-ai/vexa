"""Every path that deletes something of a meeting, against a hold on the meeting, its account and its workspace."""
from __future__ import annotations

import inspect
import re

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from vexa_meeting_api.meeting.record.account_erase import build_router as erase_router
from vexa_meeting_api.meeting.record.delete import MeetingDeletion
from vexa_meeting_api.meeting.record.erase_speaker import SpeakerErase
from vexa_meeting_api.meeting.retention.hold import HoldRefusal, LegalHoldActive, LegalHoldUnreadable, loses
from vexa_meeting_api.meeting.retention.router import answer_held
from vexa_meeting_api.outputs.recordings.deletion import delete_owned_recording, erase_prefix
from vexa_meeting_api.outputs.recordings.errors import ObjectsLeft
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.signal_tape_budget import sweep_signal_tapes
from vexa_meeting_api.outputs.transcribe.previous import PreviousTranscripts
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.schedule.calendar_sync.occurrences import parse_iso
from vexa_meeting_api.schedule.calendar_sync.sync import sync_user

USER, MEETING = 7, 41
HOLDS = [("meeting", str(MEETING)), ("account", str(USER)), ("workspace", "w1")]
every_hold = pytest.mark.parametrize("scope,target", HOLDS)


def _store(status="completed", **data) -> InMemoryTranscriptStore:
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        meeting_id=MEETING, user_id=USER, platform="google_meet", native_meeting_id="room", status=status,
        end_time="2026-06-20T10:00:00Z", data={"workspace_id": "w1", "title": "Plan", "notes": "said", **data},
        segments=[{"segment_id": "s1", "start": 0, "end": 1, "text": "said aloud", "language": "en"}])
    return store


async def _hold(store, scope="meeting", target=str(MEETING)) -> int:
    return (await store.place_hold(scope, target, reason="case", placed_by=1, placed_as="operator"))["id"]


def _deletion(store, gone: list, stopped: list = None) -> MeetingDeletion:
    async def recording(r):
        gone.append(r["id"])
        return [r["id"]]

    async def fixtures(user_id, meeting_id):
        gone.append("fixtures")
        return []

    async def stop(user_id, platform, native):
        stopped.append(native)

    return MeetingDeletion(store, None, lambda *a, **k: {}, artifact_object_deleter=recording,
                           fixture_object_deleter=fixtures, meeting_stopper=stop if stopped is not None else None)


@every_hold
async def test_a_finished_meeting_is_not_deleted_and_is_once_the_hold_is_lifted(scope, target):
    store, gone = _store(recordings=[{"id": 1}]), []
    hold = await _hold(store, scope, target)
    before = repr(store._meetings)
    with pytest.raises(LegalHoldActive):
        await _deletion(store, gone).delete(USER, MEETING)
    assert gone == [] and repr(store._meetings) == before

    await store.lift_hold(hold, lifted_by=1)
    await _deletion(store, gone).delete(USER, MEETING)
    assert gone == [1, "fixtures"] and await store.is_erased(MEETING)


@every_hold
async def test_a_plan_is_not_deleted(scope, target):
    store = _store(status="scheduled")
    await _hold(store, scope, target)
    with pytest.raises(LegalHoldActive):
        await _deletion(store, []).delete(USER, MEETING)
    assert MEETING in store._meetings


async def test_a_hold_placed_between_the_steps_stops_the_next_one():
    store = _store(recordings=[{"id": 1}])
    await store.prepare_completed_artifact_deletion(USER, MEETING)
    await _hold(store)
    with pytest.raises(LegalHoldActive):
        await store.finalize_completed_artifact_deletion(USER, MEETING)
    assert store._meetings[MEETING]["segments"]


async def test_a_held_call_keeps_its_bot(monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, stopped = _store(status="active"), []
    await _hold(store)
    with pytest.raises(LegalHoldActive):
        await _deletion(store, [], stopped).delete(USER, MEETING)
    assert stopped == []


async def test_a_deletion_put_off_to_the_end_waits_for_the_hold(monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, stopped = _store(status="active"), []
    deletion = _deletion(store, [], stopped)
    assert (await deletion.delete(USER, MEETING))["kind"] == "deferred"
    hold = await _hold(store)
    store._meetings[MEETING]["status"] = "completed"
    assert await deletion.complete_deferred(USER, MEETING) is None
    assert await store.waiting_for_hold() == [] and store._meetings[MEETING]["segments"]
    await store.lift_hold(hold, lifted_by=1)
    assert await store.waiting_for_hold() == [{"id": MEETING, "user_id": USER}]


async def test_holds_that_cannot_be_read_refuse_the_deletion():
    store = _store()
    store.holds_unreadable = True
    with pytest.raises(LegalHoldUnreadable):
        await _deletion(store, []).delete(USER, MEETING)
    assert store._meetings[MEETING]["segments"]


@every_hold
async def test_one_recording_is_not_deleted(scope, target):
    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=MEETING, user_id=USER, session_uid="s", status="completed", data={"workspace_id": "w1"})
    key = f"recordings/{USER}/1/s/audio/master.wav"
    repo._meetings[MEETING]["recordings"] = [{"id": 1, "user_id": USER, "session_uid": "s", "media_files": []}]
    storage.blobs[key] = b"x"
    repo._holds.append({"id": 1, "scope": scope, "target": target, "lifted_at": None})
    with pytest.raises(LegalHoldActive):
        await delete_owned_recording(repo, storage, user_id=USER, recording_id=1)
    assert key in storage.blobs and "deletion_pending" not in repo._meetings[MEETING]["recordings"][0]
    repo._holds.clear()
    await delete_owned_recording(repo, storage, user_id=USER, recording_id=1)
    assert key not in storage.blobs


@every_hold
def test_the_account_is_not_erased_and_no_bot_is_asked_to_leave(scope, target, monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")
    store, storage, called = _store(), InMemoryStorage(), []
    store.seed_meeting(meeting_id=42, user_id=USER, platform="google_meet", native_meeting_id="live", status="active")
    storage.blobs[f"recordings/{USER}/9/s/audio/0.wav"] = b"named by no row"
    store._holds.append({"id": 1, "scope": scope, "target": target, "lifted_at": None})

    async def never(*a, **k):
        called.append(a)

    app = FastAPI()
    answer_held(app)
    app.include_router(erase_router(store, storage, erase_meeting=never, meeting_stopper=never, forget_sign_ins=never,
                                    forget_server=never, internal_secret="s"))
    r = TestClient(app).post(f"/internal/users/{USER}/erase", headers={"X-Internal-Secret": "s"})
    assert (r.status_code, r.json()["code"]) == (409, "legal_hold")
    assert isinstance(r.json()["detail"], str)      # what identity hands on
    assert called == [] and len(storage.blobs) == 1


@every_hold
async def test_the_storage_budget_leaves_a_held_tape_and_takes_the_next(scope, target):
    store, storage = _store(), InMemoryStorage()
    held, free = f"signal/{USER}/{MEETING}/s/tape", "signal/8/50/s/tape"
    storage.blobs.update({held: b"x" * 10, free: b"x" * 10})
    await _hold(store, scope, target)
    out = await sweep_signal_tapes(storage, deleting=store.deleting, budget_bytes=1, min_age_s=0, now=4e9)
    assert held in storage.blobs and free not in storage.blobs
    assert (out["held"], out["evicted"]) == (1, 1)


@every_hold
async def test_the_transcript_a_new_one_replaced_is_kept(scope, target):
    store, storage = _store(), InMemoryStorage()
    versions = PreviousTranscripts(storage, store.deleting)
    await versions.keep(USER, MEETING, "v1", [])
    hold = await _hold(store, scope, target)
    await versions.drop(USER, MEETING, "v1")
    assert len(storage.blobs) == 1
    await store.lift_hold(hold, lifted_by=1)
    await versions.drop(USER, MEETING, "v1")
    assert not storage.blobs


async def test_what_is_noted_may_grow_and_not_shrink():
    store = _store(metadata={"crm": "a"}, docs=[{"path": "p", "workspace": "w"}])
    await _hold(store)
    await store.annotate_meeting(USER, MEETING, metadata={"ticket": "9"})
    for lossy in ({"title": "Other"}, {"notes": ""}, {"metadata": {"crm": None}}):
        with pytest.raises(LegalHoldActive):
            await store.annotate_meeting(USER, MEETING, **lossy)
    assert store._meetings[MEETING]["data"]["metadata"] == {"crm": "a", "ticket": "9"}
    assert store._meetings[MEETING]["data"]["title"] == "Plan"


async def test_a_held_meeting_does_not_leave_its_workspace():
    store = _store(status="scheduled")
    await _hold(store, "workspace", "w1")
    with pytest.raises(LegalHoldActive):
        await store.bind_workspace(USER, "google_meet", "room", "w2")
    for other in ("w2", None):
        with pytest.raises(LegalHoldActive):
            await store.update_planned_meeting(USER, MEETING, {"workspace_id": other})
    assert await store.bind_workspace(USER, "google_meet", "room", "w1") == "w1"


PEOPLE = [{"name": "Ann", "email": "ann@example.test"}]


async def test_a_held_plan_keeps_its_subject_and_people_and_may_move():
    store = _store(status="scheduled", attendees=PEOPLE, agenda="page")
    await _hold(store)
    for lossy in ({"title": None}, {"title": "Other"}, {"attendees": []}, {"agenda": None},
                  {"title": None, "scheduled_at": None, "constructed_meeting_url": None}):
        before = repr(store._meetings)
        with pytest.raises(LegalHoldActive):
            await store.update_planned_meeting(USER, MEETING, lossy)
        assert repr(store._meetings) == before
    moved = {"scheduled_at": "2027-02-01T09:00:00Z", "attendees": [*PEOPLE, {"name": "Bo"}], "auto_join": False}
    data = (await store.update_planned_meeting(USER, MEETING, moved))["data"]
    assert (data["title"], data["scheduled_at"], len(data["attendees"])) == ("Plan", "2027-02-01T09:00:00Z", 2)


async def test_the_calendar_moves_a_held_plan_and_leaves_its_subject_and_people():
    store = _store(status="scheduled", attendees=PEOPLE, calendar_uid="u1", calendar_managed=True,
                   scheduled_at="2027-01-01T09:00:00+00:00")
    await _hold(store)
    event = {"uid": "u1", "title": "Other", "scheduled_at": "2027-01-02T09:00:00+00:00", "platform": None,
             "native_meeting_id": None, "meeting_url": None, "attendees": []}
    for _ in range(2):
        await sync_user(store, USER, {"events": [event], "cancelled_uids": []})
        data = store._meetings[MEETING]["data"]
        assert (data["title"], data["attendees"], data["scheduled_at"]) == ("Plan", PEOPLE, event["scheduled_at"])


async def test_a_cancelled_event_leaves_its_held_plan_without_a_bot():
    store = _store(status="scheduled", attendees=PEOPLE, calendar_uid="u1", calendar_managed=True,
                   scheduled_at="2027-01-01T09:00:00+00:00", auto_join=True)
    await _hold(store)
    await sync_user(store, USER, {"events": [], "cancelled_uids": ["u1"]})
    data = store._meetings[MEETING]["data"]
    assert (data["title"], data["attendees"], data["auto_join"]) == ("Plan", PEOPLE, False)


async def test_an_erase_leaves_no_person_and_nothing_written_about_the_meeting():
    source = {"id": "c", "uid": "u1", "event": {"component": {"properties": {"ATTENDEE": "ann@example.test"}}}}
    store = _store(attendees=PEOPLE, metadata={"summary": "Ann agreed"}, docs=[{"path": "ann"}], agenda="ann",
                   share_viewers=PEOPLE, bot_logs=["Ann joined"], calendar_sources=[source], calendar_uid="u1")
    await _deletion(store, []).delete(USER, MEETING)
    data = store._meetings[MEETING]["data"]
    assert "ann" not in repr(data).lower() and "said" not in repr(data)
    assert "title" not in data
    assert (data["calendar_uid"], data["calendar_sources"]) == ("u1", [{"id": "c", "uid": "u1"}])
    assert await store.is_erased(MEETING)
    data["attendees"] = PEOPLE
    assert not await store.is_erased(MEETING)


async def test_an_erase_leaves_nothing_that_0_10_wrote_of_the_meeting():
    store = _store(chat_messages=[{"sender": "Ann", "text": "hello"}], name="Ann and Bo", participants=["Ann"],
                   speaker_events=[{"event_type": "SPEAKER_START", "participant_name": "Ann"}])
    await _deletion(store, []).delete(USER, MEETING)
    data = store._meetings[MEETING]["data"]
    assert "Ann" not in repr(data) and await store.is_erased(MEETING)
    data["speaker_events"] = [{"participant_name": "Ann"}]
    assert not await store.is_erased(MEETING)


async def test_an_erase_keeps_only_what_is_named_and_what_billing_reads():
    gap = {"start": 1.0, "end": 4.0, "speaker": "Ann", "reason": "stt_rejected"}
    kept = {"segments_captured": 3, "service_authority": {"decision_id": "d"}, "status_transition": [{"to": "completed"}],
            "service_provenance": {"provider": "vexa"}, "completion_reason": "stopped", "scheduled_at": "2026-06-20T09:00:00Z"}
    store = _store(transcript_gaps=[gap], a_field_of_tomorrow="Ann", last_error={"error_details": "Ann"}, **kept)
    await _deletion(store, []).delete(USER, MEETING)
    data = store._meetings[MEETING]["data"]
    assert "Ann" not in repr(data) and await store.is_erased(MEETING)
    assert {k: data[k] for k in kept} == kept
    assert data["transcript_gaps"] == [{"start": 1.0, "end": 4.0}]


def test_what_a_bot_run_writes_on_the_row_is_kept_or_erased_on_purpose():
    """A new field of the lifecycle record has to be put on one side."""
    from vexa_meeting_api.bots.lifecycle.record import MeetingRecord
    from vexa_meeting_api.outputs.transcripts.ports import KEPT_FIELDS

    written = set(re.findall(r'd\["([a-z_]+)"\] =', inspect.getsource(MeetingRecord.data.fget))) | {"status_transition"}
    assert written - KEPT_FIELDS == {"last_error", "reason", "bot_logs", "bot_logs_truncated",
                                      "retained_context", "audio_levels"}


async def test_an_erase_leaves_no_free_text():
    """Every field that may hold free text, wherever it lies: an auto-join refused by the block list names the invitee."""
    from vexa_meeting_api.doors.outbound.stored_text import TEXT_KEYS

    said = "the invitee matches the block-list entry 'ann@example.test'"
    in_fields = {
        "status_transition": [{"to": "failed", "reason": said, "error_details": said}],
        "completion_history": [{"completion_reason": "stopped", "failure_reason": said}],
        "join_evidence": {"reason": "unknown", "detail": said},
        "stt_fault": {"kinds": [{"kind": "bad_request", "count": 1, "status": 400, "detail": said}], "total": 1},
        "recording_fault": {"kind": "disk", "detail": said},
        "meet_respawn": {"spawn": {"chat_notice": said},
                         "attempts": [{"at": "2026-06-20T09:00:00Z", "refused": True, "detail": said}]},
    }
    data = {key: in_fields.get(key, said) for key in TEXT_KEYS}
    data["bot_hot_ran"] = {"problems": [said], "join": {"source": "image", "fallback": "not_loaded", "fallback_detail": said}}
    data["bot_hot_before"] = [{"status": "failed", "bot_hot": {"variant": "default", "stopped": {"b": "joins failed"}},
                               "bot_hot_ran": {"join": {"source": "image", "fallback_detail": said}}}]
    data["bot_hot"] = {"variant": "b", "problems": [said]}
    data["service_authority"] = {"allowed": True, "message": said}
    store = _store(**data, booking={"at": "2026-06-20T09:00:00Z", "spawned": True})
    await _deletion(store, []).delete(USER, MEETING)
    left = store._meetings[MEETING]["data"]
    assert "ann@example.test" not in repr(left) and await store.is_erased(MEETING)
    assert left["status_transition"] == [{"to": "failed"}] and left["join_evidence"] == {"reason": "unknown"}
    assert left["stt_fault"] == {"kinds": [{"kind": "bad_request", "count": 1, "status": 400}], "total": 1}
    assert left["meet_respawn"] == {"attempts": [{"at": "2026-06-20T09:00:00Z", "refused": True}]}
    assert left["bot_hot_before"][0]["bot_hot"]["stopped"] == {"b": "joins failed"}       # the automatic stop reads it
    assert left["bot_hot"] == {"variant": "b"} and left["service_authority"] == {"allowed": True}
    assert left["booking"] == {"at": "2026-06-20T09:00:00Z", "spawned": True}      # an account's no-shows are counted


async def test_an_import_does_not_write_over_a_held_meeting():
    store = _store()
    await _hold(store)
    at = parse_iso("2026-06-20T09:00:00Z")
    with pytest.raises(HoldRefusal):
        await store.complete_transcript_import(USER, MEETING, segments=[], started_at=at, ended_at=at,
                                               source="file", session_uid="u")


@every_hold
async def test_one_persons_words_stay_while_it_is_held(scope, target):
    store, storage = _store(), InMemoryStorage()
    store._meetings[MEETING]["segments"]["s1"]["speaker"] = "Ann"
    version = b'{"rows": [{"segment_id": "o", "speaker": "Ann"}]}'
    storage.blobs[f"previous-transcripts/{USER}/{MEETING}/v1.json"] = version
    erase = SpeakerErase(store, None, lambda *a, **k: {}, versions=PreviousTranscripts(storage, store.deleting))
    hold = await _hold(store, scope, target)
    before = repr(store._meetings) + repr(storage.blobs)
    with pytest.raises(LegalHoldActive):
        await erase.erase(USER, MEETING, "Ann")
    store.holds_unreadable = True
    with pytest.raises(LegalHoldUnreadable):
        await erase.erase(USER, MEETING, "Ann")
    store.holds_unreadable = False
    assert repr(store._meetings) + repr(storage.blobs) == before

    await store.lift_hold(hold, lifted_by=1)
    assert (await erase.erase(USER, MEETING, "Ann"))["status"] == "erased"


async def test_a_deletion_the_store_did_not_do_is_an_error():
    class Keeps(InMemoryStorage):
        async def delete(self, key):
            pass

    storage = Keeps()
    storage.blobs["signal/7/41/s/tape"] = b"x"
    with pytest.raises(ObjectsLeft):
        await erase_prefix(storage, "signal/7/41/")


@pytest.mark.parametrize("before,after,lost", [
    ({"a": 1}, {"a": 1, "b": 2}, False), ({"a": 1}, {"a": 2}, True), ({"a": {"x": 1}}, {"a": {}}, True),
    ([1], [2, 1], False), ([1], [], True), ({"a": None, "b": ""}, {}, False)])
def test_loses(before, after, lost):
    assert loses(before, after) is lost


def test_a_field_with_free_text_keeps_named_keys_only():
    from vexa_meeting_api.doors.outbound.stored_text import TEXT_KEYS
    from vexa_meeting_api.outputs.transcripts.ports import KEPT_FIELDS, KEPT_WITHIN, without_erased_fields

    assert KEPT_FIELDS & set(TEXT_KEYS) <= set(KEPT_WITHIN) <= KEPT_FIELDS
    for field in KEPT_WITHIN:
        for value in ("Ann", ["Ann"], {"x": "Ann"}, [{"x": [{"y": "Ann"}]}]):
            once = without_erased_fields({field: value})
            assert "Ann" not in repr(once) and without_erased_fields(once) == once, (field, value)


async def test_a_meeting_made_a_plan_again_is_not_erased_by_age():
    store, gone = _store(status="scheduled"), []
    with pytest.raises(HTTPException) as refused:
        await _deletion(store, gone).delete(USER, MEETING, may_defer=False, account=True, plans=False)
    assert refused.value.status_code == 409 and MEETING in store._meetings and not gone
