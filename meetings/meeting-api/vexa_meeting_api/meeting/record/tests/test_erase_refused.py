"""What somebody said before they asked in the chat to be left out is erased once the meeting has ended."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException

from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.meeting.record.erase_refused import RefusedErase
from vexa_meeting_api.meeting.record.erase_speaker import SpeakerErase
from vexa_meeting_api.meeting.record.projection import project_response_data
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.transcribe import PreviousTranscripts
from vexa_meeting_api.outputs.transcripts import refusals
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcripts.ingest import ingest

OWNER, MEETING = 7, 41
SEGMENTS = [{"segment_id": "a1", "start": 0, "end": 1, "text": "ann speaks", "speaker": "Ann  Lee", "source": "audio"},
            {"segment_id": "b1", "start": 1, "end": 2, "text": "bob speaks", "speaker": "Bob", "source": "audio"}]


def _store(*, status="completed", ended_s_ago=600, segments=SEGMENTS, **data) -> InMemoryTranscriptStore:
    store = InMemoryTranscriptStore()
    store.seed_meeting(meeting_id=MEETING, user_id=OWNER, platform="google_meet", native_meeting_id="abc", status=status,
                       segments=segments, data=data)
    store._meetings[MEETING]["end_time"] = _ago(ended_s_ago)
    return store


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


def _job(store, *, told=None, logged=None) -> RefusedErase:
    def log(event, **fields):
        (logged if logged is not None else []).append((event, fields))
        return {}

    erase = SpeakerErase(store, None, log, versions=PreviousTranscripts(InMemoryStorage(), store.deleting),
                         announce=lambda row, **what: (told if told is not None else []).append(what))
    return RefusedErase(store, erase, log)


async def _asks(store, name="ann lee", meeting_id=MEETING) -> None:
    await ingest(store, None, {"payload": json.dumps(
        {"type": "participant_refused", "meeting_id": meeting_id, "speaker": name})})


def _said(store) -> set:
    return set(store._meetings[MEETING]["segments"])


def _waiting(store) -> list:
    return refusals.names(store._meetings[MEETING]["data"])


async def test_what_they_said_before_goes_after_the_meeting_and_so_does_the_name():
    store, told, logged = _store(status="active", ended_s_ago=0), [], []
    job = _job(store, told=told, logged=logged)
    await _asks(store)
    await _asks(store, "Ann LEE")
    await job.one_pass()
    assert _said(store) == {"a1", "b1"} and _waiting(store) == ["ann lee"], "nothing is erased while the meeting runs"

    store._meetings[MEETING].update(status="completed", end_time=_ago(30))
    await job.one_pass()
    assert _said(store) == {"a1", "b1"}, "the last words of the others may still be on their way"

    store._meetings[MEETING]["end_time"] = _ago(200)
    await job.one_pass()
    assert _said(store) == {"b1"} and "refused_speakers" not in store._meetings[MEETING]["data"]
    assert told == [{"segment_ids": ["a1"], "segments": 1}]
    assert "ann" not in repr(logged).lower() and "ann" not in repr(store._meetings[MEETING]).lower()
    await job.one_pass()
    assert await store.refusals_noted() == [], "the loop has nothing left to look at"


async def test_a_name_nothing_was_found_under_waits_for_words_that_come_late():
    store = _store(segments=SEGMENTS[1:], ended_s_ago=600)
    await _asks(store)
    await _job(store).one_pass()
    assert _waiting(store) == ["ann lee"]
    store._meetings[MEETING]["segments"]["a1"] = SEGMENTS[0]
    await _job(store).one_pass()
    assert _said(store) == {"b1"} and _waiting(store) == []

    store, logged = _store(segments=SEGMENTS[1:], ended_s_ago=71 * 60), []
    await _asks(store)
    await _job(store, logged=logged).one_pass()
    assert _waiting(store) == [] and _said(store) == {"b1"}
    assert [e for e, _ in logged] == ["refused_speaker_nothing_found"]


async def test_a_legal_hold_keeps_the_words_and_the_request():
    store, logged = _store(), []
    hold = await store.place_hold("account", str(OWNER), reason="court", placed_by=1, placed_as="admin")
    await _asks(store)
    await _job(store, logged=logged).one_pass()
    assert _said(store) == {"a1", "b1"} and _waiting(store) == ["ann lee"]
    assert logged[-1][0] == "refused_speaker_erase_waits" and logged[-1][1]["fields"] == {"reason": "legal_hold"}
    await store.lift_hold(hold["id"], lifted_by=1)
    await _job(store).one_pass()
    assert _said(store) == {"b1"} and _waiting(store) == []


async def test_a_meeting_a_room_asked_for_has_no_owner_and_is_erased_too():
    store = _store(room_principal={"principal": 90, "principal_workspace": "ws_1"})
    await _asks(store)
    by_hand = _job(store).erase
    with pytest.raises(HTTPException) as refused:
        await by_hand.erase(OWNER, MEETING, "Ann  Lee")
    assert refused.value.status_code == 404 and _said(store) == {"a1", "b1"}, "the payer does not own it"
    await _job(store).one_pass()
    assert _said(store) == {"b1"} and _waiting(store) == []


async def test_a_note_that_was_lost_is_found_in_the_table_and_one_fault_does_not_stop_the_others():
    store, logged = _store(refused_speakers=["Bob"]), []
    store.seed_meeting(meeting_id=42, user_id=OWNER, platform="google_meet", native_meeting_id="def",
                       status="completed", segments=[], data={"refused_speakers": ["Bob"]})
    real = store.refusals_of

    async def broken(meeting_id):
        if meeting_id == MEETING:
            raise RuntimeError("Bob is in this message")
        return await real(meeting_id)

    store.refusals_of = broken
    await _job(store, logged=logged).one_pass()
    assert not logged, "without a note and without a search nothing is looked at"
    await _job(store, logged=logged).one_pass(search=True)
    assert _waiting(store) == ["Bob"] and "refused_speakers" not in store._meetings[42]["data"]
    assert [e for e, _ in logged if e.endswith("failed")] == ["refused_speaker_erase_failed"] and "Bob" not in repr(logged)
    store.refusals_of = real
    await _job(store).one_pass(search=True)
    assert _said(store) == {"a1"}


async def test_nobody_reads_who_asked():
    data = {"title": "Plan", "refused_speakers": ["Ann"]}
    for owner in (True, False):
        assert "refused_speakers" not in project_response_data(data, viewer_is_owner=owner)
    assert "refused_speakers" not in clean_meeting_data(data)


@pytest.mark.parametrize("name", ["", "  ", "Unknown", "x" * 513, None, 7, ["Ann"]])
async def test_what_names_nobody_is_not_kept(name):
    store = _store()
    await _asks(store, name)
    assert _waiting(store) == []


def test_the_rules_of_what_is_kept():
    data = refusals.remembered({"title": "Plan"}, " Ann ")
    assert data == {"title": "Plan", "refused_speakers": ["Ann"]} and refusals.remembered(data, "ANN") is data
    assert refusals.forgotten(data, "Ann") == {"title": "Plan"}
    deleted = {"artifact_deletion": {"at": "2026-06-20T00:00:00Z"}}
    assert refusals.remembered(deleted, "Ann") is deleted
    full = {"refused_speakers": [f"p{i}" for i in range(refusals.MAX_REFUSALS)]}
    assert refusals.remembered(full, "Ann") is full
    assert refusals.spellings("ann lee", ["Ann  Lee", "Bob", None, "ann lee"]) == ["Ann  Lee", "ann lee"]


@pytest.mark.parametrize("name", ["Ann \ud83d", "An\x00n Lee", "Ann " + "e" * 300])
async def test_a_name_no_row_can_hold_as_it_is_still_finds_its_words(name):
    """The line is stored under the name made storable, so the request is noted and matched under the same one."""
    from vexa_meeting_api.outputs.transcripts.sql_segments import segment_upsert_rows

    stored, = segment_upsert_rows(MEETING, [{**SEGMENTS[0], "speaker": name}])
    store = _store(segments=[{**SEGMENTS[0], "speaker": stored["speaker"]}, SEGMENTS[1]], ended_s_ago=600)
    await _asks(store, name)
    waiting, = _waiting(store)
    assert "\x00" not in waiting and waiting.encode("utf-8")
    await _job(store).one_pass()
    assert _said(store) == {"b1"} and _waiting(store) == []
