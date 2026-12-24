"""Erasing a person's words with ``recordings: silence``: what is refused, what is kept for the cut, and in what order."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.events.webhooks.envelope import clean_meeting_data
from vexa_meeting_api.meeting.record.projection import project_response_data
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.outputs.recordings.signal_tapes import signal_meeting_prefix
from vexa_meeting_api.outputs.silence import record
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcripts.ports import without_erased_fields

OWNER, MEETING, T0 = 7, 41, 1_790_000_000
H = {"x-user-id": str(OWNER)}
URL = f"/meetings/{MEETING}/speakers/erase"
VERSION = f"previous-transcripts/{OWNER}/{MEETING}/v1.json"
RECORDING = {"id": 9001, "user_id": OWNER, "session_uid": "s", "status": "completed",
             "completed_at": datetime.fromtimestamp(T0 + 100, timezone.utc).isoformat(),
             "media_files": [{"type": "audio", "format": "webm", "storage_backend": "minio",
                              "storage_path": f"recordings/{OWNER}/9001/s/audio/000000.webm",
                              "capture_started_at_ms": T0 * 1000}]}


def _line(sid, start, end, speaker, source="audio") -> dict:
    return {"segment_id": sid, "start": T0 + start, "end": T0 + end, "text": f"said {sid}", "speaker": speaker,
            "source": source}


LINES = [_line("a1", 20, 25, "Ann"), _line("b1", 0, 50, "Bob"), _line("c1", 60, 90, "Cy")]


def _setup(*, segments=LINES, earlier=(), **data):
    store, storage = InMemoryTranscriptStore(), InMemoryStorage()
    store.seed_meeting(meeting_id=MEETING, user_id=OWNER, platform="google_meet", native_meeting_id="room",
                       status="completed", segments=segments, data={"title": "Plan", "recordings": [RECORDING], **data})
    if earlier:
        storage.blobs[VERSION] = json.dumps({"rows": list(earlier)}).encode()
    client = TestClient(create_app(transcript_store=store, storage=storage), raise_server_exceptions=False)
    return store, storage, client


def _ask(client, speaker="Ann", **more):
    return client.post(URL, headers=H, json={"speaker": speaker, "recordings": "silence", **more})


def _data(store) -> dict:
    return store._meetings[MEETING]["data"]


async def test_the_times_are_kept_without_a_name_and_the_cut_is_due_once_the_words_are_gone():
    store, _, client = _setup(earlier=[_line("o1", 70, 71, "Ann")])
    answer = _ask(client)
    assert answer.status_code == 200, answer.text
    assert answer.json()["recording"] == {"recording_id": 9001, "state": "waiting",
                                          "requested_at": _data(store)[record.FIELD]["requested_at"]}
    assert answer.json()["still_there"]["recordings"] == [9001]
    assert set(store._meetings[MEETING]["segments"]) == {"b1", "c1"}
    times = _data(store)[record.TIMES]
    assert times["doubt"] == [[20_000, 25_001], [70_000, 71_001]] and times["others"] == [[0, 50_001], [60_000, 90_001]]
    assert "Ann" not in repr(_data(store)) and await store.silencings_noted() == [MEETING]


async def test_without_the_choice_the_recording_is_left_as_it_is():
    store, _, client = _setup()
    answer = client.post(URL, headers=H, json={"speaker": "Ann"}).json()
    assert "recording" not in answer and record.FIELD not in _data(store) and record.TIMES not in _data(store)
    assert await store.silencings_noted() == []


@pytest.mark.parametrize("setup,code", [
    ({"recordings": []}, "no_recording"),
    ({"recordings": [RECORDING, {**RECORDING, "id": 9002}]}, "several_recordings"),
    ({"recordings": [{**RECORDING, "gaps": [{"start_ms": 1, "end_ms": 2}]}]}, "recording_incomplete"),
    ({"recordings": [{**RECORDING, "media_files": [*RECORDING["media_files"], {"type": "hls"}]}]}, "recording_has_video"),
    ({"segments": [{**LINES[0], "start": 1, "end": 2}]}, "transcript_clock_unknown"),
    ({"segments": [*LINES, _line("d1", 500, 510, "Bob")]}, "recording_clock_mismatch"),
    ({"segments": LINES[1:]}, "no_speaker_times")])
def test_a_recording_that_cannot_be_cut_refuses_the_whole_request(setup, code):
    store, _, client = _setup(**setup)
    before = repr(store._meetings[MEETING])
    refused = _ask(client)
    assert (refused.status_code, refused.json()["code"]) == (409, code) and "Ann" not in refused.text
    assert repr(store._meetings[MEETING]) == before


def test_asked_again_before_it_was_cut_it_goes_on_with_the_times_it_has():
    store, _, client = _setup()
    _ask(client)
    before = dict(_data(store))
    again = _ask(client).json()
    assert again["status"] == "nothing_left" and again["recording"]["state"] == "waiting"
    assert _data(store) == before


def test_asked_after_the_words_are_gone_there_are_no_times():
    store, _, client = _setup()
    client.post(URL, headers=H, json={"speaker": "Ann"})
    assert _ask(client).json()["code"] == "no_speaker_times"


def test_a_second_person_is_added_to_a_cut_that_was_not_made():
    store, _, client = _setup()
    _ask(client)
    first = _data(store)[record.FIELD]["id"]
    assert _ask(client, "Cy").status_code == 200
    times = _data(store)[record.TIMES]
    assert times["doubt"] == [[20_000, 25_001], [60_000, 90_001]] and times["others"] == [[0, 50_001]]
    assert _data(store)[record.FIELD]["id"] != first, "a cut under way does not know the second person"


def test_nobody_is_added_while_files_with_the_voice_are_still_deleted():
    store, _, client = _setup()
    _data(store)[record.FIELD] = {"id": "x", "recording_id": 9001, "state": "removing", "attempts": 0}
    assert _ask(client).json()["code"] == "silencing_unfinished"
    assert "a1" in store._meetings[MEETING]["segments"]


async def test_a_crash_after_the_plan_leaves_the_words_and_the_next_request_has_all_the_times():
    store, storage, client = _setup(earlier=[_line("o1", 70, 71, "Ann")])
    real = store.erase_speaker

    async def crash(*_, **__):
        raise RuntimeError("the process is gone")

    store.erase_speaker = crash
    assert _ask(client).status_code == 500
    assert _data(store)[record.FIELD]["state"] == "planned" and "a1" in store._meetings[MEETING]["segments"]
    assert json.loads(storage.blobs[VERSION])["rows"] == []
    assert await store.find_silencings() == [], "nothing is cut while the words are there"
    store.erase_speaker = real
    assert _ask(client).json()["recording"]["state"] == "waiting"
    assert [70_000, 71_001] in _data(store)[record.TIMES]["doubt"]


def test_a_later_request_without_the_choice_drops_a_plan_that_was_not_reached():
    store, _, client = _setup()
    _data(store).update({record.FIELD: {"id": "x", "recording_id": 9001, "state": "planned", "attempts": 0},
                         record.TIMES: {"doubt": []}})
    client.post(URL, headers=H, json={"speaker": "Ann"})
    assert record.FIELD not in _data(store) and record.TIMES not in _data(store)


async def test_a_hold_refuses_it_all():
    store, _, client = _setup()
    await store.place_hold("meeting", str(MEETING), reason="case", placed_by=1, placed_as="operator")
    assert _ask(client).json()["code"] == "legal_hold"
    assert record.FIELD not in _data(store) and "a1" in store._meetings[MEETING]["segments"]


def test_nobody_reads_the_times_and_only_the_owner_the_state():
    data = {"title": "Plan", record.FIELD: {"state": "waiting"}, record.TIMES: {"doubt": [[1, 2]]}}
    assert project_response_data(data, viewer_is_owner=True) == {"title": "Plan", record.FIELD: {"state": "waiting"}}
    assert project_response_data(data, viewer_is_owner=False) == clean_meeting_data(data) == {"title": "Plan"}
    assert without_erased_fields(data) == {"title": "Plan"}


def test_the_raw_capture_goes_whole_when_that_is_asked():
    store, storage, client = _setup()
    tape = signal_meeting_prefix(user_id=OWNER, meeting_id=MEETING) + "s/tape.jsonl"
    storage.blobs[tape] = b"the voice"
    assert client.post(URL, headers=H, json={"speaker": "Ann"}).json()["still_there"]["raw_capture"] is True
    answer = client.post(URL, headers=H, json={"speaker": "Ann", "raw_capture": "delete"}).json()
    assert answer["raw_capture_files_deleted"] == 1 and answer["still_there"]["raw_capture"] is False
    assert tape not in storage.blobs


@pytest.mark.parametrize("choice", [{"recordings": "delete"}, {"recordings": True}, {"recordings": None},
                                    {"raw_capture": "silence"}, {"raw_capture": True}])
def test_another_choice_is_refused(choice):
    store, _, client = _setup()
    r = client.post(URL, headers=H, json={"speaker": "Quill", **choice})
    assert r.status_code == 422 and "Quill" not in r.text
