"""``participant_audio`` on POST /bots: off by default, refused where it cannot be done, and the address and
secret reach the bot's launch document and nothing else.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.lifecycle.meet_respawn.block import SPAWN_FIELDS, initial_block
from vexa_meeting_api.bots.spawn import bot_context, build_router
from vexa_meeting_api.bots.spawn.admission_queue import replay_of
from vexa_meeting_api.bots.spawn.errors import ParticipantAudioRefused
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.request_options import resolve_participant_audio
from vexa_meeting_api.bots.spawn.steps import SpawnRequest, participant_audio
from vexa_meeting_api.bots.spawn.steps.meeting_row import RunFacts, continued_row, new_row, respawned_row
from vexa_meeting_api.bots.spawn.steps.sign_in import SignIn
from vexa_meeting_api.meeting.record.projection import project_response_data

HEADERS = {"x-user-id": "7"}
SAVED = {"url": "wss://sound.example.com/in", "secret": "s" * 43}
CONTEXT = {"bot_name": "Vexa", "participant_audio": SAVED}
MEET = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij", "chat_stop_words": ["stop recording"],
        "chat_notice": "Write stop recording to end it."}
ZOOM = {"platform": "zoom", "native_meeting_id": "81234567890", "meeting_url": "https://zoom.us/j/81234567890"}


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setenv("VEXA_PARTICIPANT_AUDIO", "true")


@pytest.fixture()
def post(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example")

    def send(body, context=CONTEXT, headers=HEADERS):
        async def fetch(user_id):
            return context
        monkeypatch.setattr(bot_context, "fetch_bot_context", fetch)
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        app = FastAPI()
        app.include_router(build_router(repo, runtime))
        answer = TestClient(app).post("/bots", headers=headers, json=body)
        return answer, runtime
    return send


@pytest.mark.parametrize("meeting", [MEET])
def test_asked_for_it_reaches_the_bot_and_not_the_answer(post, meeting):
    r, runtime = post({**meeting, "participant_audio": True})
    assert r.status_code == 201, r.text
    assert json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])["participantAudio"] == SAVED
    assert SAVED["secret"] not in r.text and SAVED["url"] not in r.text


def test_one_person_can_be_left_out_of_a_meeting_whose_sound_goes_out(post):
    r, runtime = post({**MEET, "participant_audio": True, "chat_notice_first": True, "chat_leave_out_words": ["not me"]})
    assert r.status_code == 201, r.text
    config = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert config["participantAudio"] == SAVED and config["chatLeaveOutWords"] == ["not me"]


@pytest.mark.parametrize("asked", [{}, {"participant_audio": False}, {"participant_audio": None}])
def test_a_saved_address_switches_nothing_on(post, asked):
    r, runtime = post({**MEET, **asked})
    assert r.status_code == 201, r.text
    assert "participantAudio" not in runtime.specs[0]["env"]["BOT_CONFIG"]
    assert SAVED["secret"] not in json.dumps(runtime.specs)
    assert "participant_audio" not in r.text


@pytest.mark.parametrize("body,context,status,words", [
    ({"platform": "teams", "native_meeting_id": "9876543210123", "passcode": "abc123"}, CONTEXT, 422, "one mixed sound"),
    ({"platform": "jitsi", "native_meeting_id": "room", "meeting_url": "https://meet.jit.si/room"}, CONTEXT, 422, "not available on jitsi"),
    (ZOOM, CONTEXT, 422, "can still refuse"),
    ({**MEET, "chat_stop_words": None}, CONTEXT, 422, "Add the words that end it"),
    ({**MEET, "chat_notice": None}, CONTEXT, 422, "needs chat_notice"),
    ({**MEET, "chat_notice": None, "chat_notice_first": False}, CONTEXT, 422, "needs chat_notice"),
    (MEET, {"bot_name": "Vexa"}, 422, "PUT /user/participant-audio"),
    (MEET, {}, 503, "try again"),
])
def test_refused_before_anything_starts(post, body, context, status, words):
    r, runtime = post({**body, "participant_audio": True}, context)
    assert r.status_code == status and words in r.text, r.text
    assert runtime.specs == []


@pytest.mark.parametrize("value", ["true", 1, "yes", {}, []])
def test_only_true_or_false(value):
    with pytest.raises(HTTPException) as e:
        resolve_participant_audio(value, "google_meet", own_key=True)
    assert e.value.status_code == 422


def test_a_worker_acting_for_a_person_cannot_ask(post):
    r, runtime = post({**MEET, "participant_audio": True}, headers={**HEADERS, "x-user-regime": "human"})
    assert r.status_code == 403 and runtime.specs == []


def test_a_queued_or_respawned_start_keeps_only_that_it_was_asked():
    assert replay_of({"participant_audio": True}) == {"participant_audio": True}
    assert "participant_audio" in SPAWN_FIELDS
    assert replay_of({"participant_audio": None}) == {}
    assert initial_block({"participant_audio": None})["spawn"] == {}


def test_a_repeated_start_without_the_address_goes_on_without_the_sound():
    ask = dict(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij", participant_audio=True,
               chat_stop_words=["stop recording"], chat_notice="Write stop recording to end it.")
    with pytest.raises(ParticipantAudioRefused):
        participant_audio(SpawnRequest(**ask), {"bot_name": "Vexa"}, SignIn())
    again = SpawnRequest(**ask, respawn_of={"id": 1})
    assert participant_audio(again, {"bot_name": "Vexa"}, SignIn()) is None
    assert participant_audio(again, {}, SignIn()) is None
    assert participant_audio(again, CONTEXT, SignIn()) == SAVED
    assert participant_audio(replace(again, chat_stop_words=None), CONTEXT, SignIn()) is None
    assert participant_audio(replace(again, chat_notice=None), CONTEXT, SignIn()) is None


@pytest.mark.parametrize("value", [None, "", "false"])
def test_switched_off_a_request_is_refused_and_a_waiting_bot_still_starts(post, monkeypatch, value):
    if value is None:
        monkeypatch.delenv("VEXA_PARTICIPANT_AUDIO")
    else:
        monkeypatch.setenv("VEXA_PARTICIPANT_AUDIO", value)
    r, runtime = post({**MEET, "participant_audio": True})
    assert r.status_code == 422 and "switched off" in r.text and runtime.specs == []
    r, runtime = post(MEET)
    assert r.status_code == 201 and len(runtime.specs) == 1
    ask = dict(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij", participant_audio=True,
               chat_stop_words=["stop recording"], chat_notice="Write stop recording to end it.")
    for waiting in ({"respawn_of": {"id": 1}}, {"admit_queued": {"id": 1}}):
        assert participant_audio(SpawnRequest(**ask, **waiting), CONTEXT, SignIn()) is None


def test_a_signed_in_image_that_does_not_know_the_field_is_refused(monkeypatch):
    monkeypatch.setenv("VEXA_SIGNED_IN_BOT_PROFILE", "meeting-bot-signed-in")
    ask = SpawnRequest(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij", participant_audio=True,
                       chat_stop_words=["stop recording"], chat_notice="Write stop recording to end it.")
    with pytest.raises(ParticipantAudioRefused):
        participant_audio(ask, CONTEXT, SignIn(authenticated=True))


def test_the_meeting_keeps_every_host_its_sound_went_to(post):
    """The owner can tell later where it went; a reader the meeting was shared with cannot."""
    r, _ = post({**MEET, "participant_audio": True})
    assert r.json()["data"]["outbound_events"] == {"participant_audio_hosts": ["sound.example.com"]}
    row = {"data": {"outbound_events": {"other": 1, "participant_audio_hosts": ["old.example.com"]}}}
    ask = SpawnRequest(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij")
    facts = RunFacts(language={}, provider=None, authority={}, signed_in=SignIn(), sound_host="sound.example.com")
    both = {"other": 1, "participant_audio_hosts": ["old.example.com", "sound.example.com"]}
    assert continued_row(ask, facts, row)["outbound_events"] == both
    assert respawned_row(ask, facts, row)["outbound_events"] == both
    silent = replace(facts, sound_host=None)
    assert "outbound_events" not in continued_row(ask, silent, row)
    assert "outbound_events" not in new_row(ask, silent, None)
    assert "outbound_events" not in project_response_data(row["data"], viewer_is_owner=False)
