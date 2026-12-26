"""Chat consent on POST /bots: ``chat_notice`` and ``chat_stop_words`` reach the bot's invocation.v1.

The bot posts the notice into the meeting chat the moment it is admitted and leaves on a stop line
(meetings/bot/src/orchestrator/chat-consent.ts). Here: the route checks both fields, the invocation carries them only
when they are set (an older bot refuses an invocation that carries them), and the result conforms to the
sealed invocation.v1. OFFLINE, over the in-memory fakes, like test_spawn_route.py.
"""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import build_invocation, build_router, mint_meeting_token
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import conforms_invocation
from vexa_meeting_api.bots.spawn.request_options import (
    CHAT_READ_PLATFORMS,
    chat_consent_fields,
    chat_leave_out_field,
    chat_notice_first_field,
)

SECRET = "test-admin-token"
USER = 7
HEADERS = {"x-user-id": str(USER)}
NOTICE = "Anna's notes is taking notes. Write stop to end it."
WORDS = ["stop", "sluta", "inga anteckningar"]


def _base():
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    return dict(meeting_id=1, platform="google_meet", meeting_url="https://meet.google.com/abc-defg-hij",
                bot_name="Anna's notes", token=token, native_meeting_id="abc-defg-hij",
                connection_id="conn-1", redis_url="redis://redis:6379/0")


def _client(repo, runtime):
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    return TestClient(app)


# ── unit: the field check ─────────────────────────────────────────────────────────────────────────

def test_fields_absent_are_none():
    assert chat_consent_fields(None, None, "zoom") == (None, None)


def test_fields_are_trimmed():
    assert chat_consent_fields(f"  {NOTICE} ", [" stop ", "sluta"], "jitsi") == (NOTICE, ["stop", "sluta"])


@pytest.mark.parametrize("notice", ["", "   ", 12, ["x"], "x" * 2001])
def test_bad_notice_is_422(notice):
    with pytest.raises(HTTPException) as e:
        chat_consent_fields(notice, None, "google_meet")
    assert e.value.status_code == 422


@pytest.mark.parametrize("words", ["stop", [], [""], ["  "], ["!?"], [3], ["x" * 65], ["w"] * 21])
def test_bad_stop_words_are_422(words):
    with pytest.raises(HTTPException) as e:
        chat_consent_fields(None, words, "google_meet")
    assert e.value.status_code == 422


@pytest.mark.parametrize("words,why", [(None, "cannot write in the chat"), (WORDS, "cannot read the chat")])
def test_a_platform_without_a_chat_is_422(words, why):
    """A caller that asked for the notice must not believe the room was told."""
    with pytest.raises(HTTPException) as e:
        chat_consent_fields(NOTICE, words, "vexa_call")
    assert e.value.status_code == 422 and why in e.value.detail


@pytest.mark.parametrize("platform", ["google_meet", "jitsi", "teams", "zoom"])
def test_a_platform_whose_chat_the_bot_reads_and_writes_takes_all_three(platform):
    assert chat_consent_fields(NOTICE, WORDS, platform) == (NOTICE, WORDS)
    assert chat_consent_fields(None, WORDS, platform) == (None, WORDS)
    assert chat_notice_first_field(True, NOTICE, platform) is True


def test_notice_first_where_the_bot_cannot_write_says_so():
    with pytest.raises(HTTPException) as e:
        chat_notice_first_field(True, None, "vexa_call")
    assert e.value.status_code == 422 and "cannot write in the chat" in e.value.detail


def test_stop_words_where_the_bot_reads_no_chat_are_422():
    with pytest.raises(HTTPException) as e:
        chat_consent_fields(None, WORDS, "vexa_call")
    assert e.value.status_code == 422 and "cannot read the chat" in e.value.detail


def test_the_send_route_takes_the_platforms_of_the_notice():
    from vexa_meeting_api.outputs.chat.errors import ChatNotSupported
    from vexa_meeting_api.outputs.chat.send import CHAT_PLATFORMS, require_chat_platform

    assert CHAT_PLATFORMS == {"google_meet", "jitsi", "teams", "zoom"} == CHAT_READ_PLATFORMS
    require_chat_platform("teams")
    require_chat_platform("zoom")
    with pytest.raises(ChatNotSupported):
        require_chat_platform("vexa_call")


def test_notice_first_is_off_unless_asked_for():
    assert chat_notice_first_field(None, None) is None
    assert chat_notice_first_field(False, None) is None
    assert chat_notice_first_field(True, NOTICE) is True


@pytest.mark.parametrize("value,notice", [(True, None), ("true", NOTICE), (1, NOTICE)])
def test_notice_first_without_a_notice_or_not_a_boolean_is_422(value, notice):
    with pytest.raises(HTTPException) as e:
        chat_notice_first_field(value, notice)
    assert e.value.status_code == 422


def test_a_queued_or_respawned_start_keeps_both_fields():
    from vexa_meeting_api.bots.spawn.admission_queue import replay_of
    from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import SPAWN_FIELDS

    fields = {"chat_notice": NOTICE, "chat_notice_first": True, "chat_stop_words": WORDS}
    assert replay_of(fields) == fields
    assert set(fields) <= set(SPAWN_FIELDS)


# ── unit: the invocation ──────────────────────────────────────────────────────────────────────────

def test_invocation_carries_both_and_conforms():
    inv = build_invocation(**_base(), chat_notice=NOTICE, chat_stop_words=WORDS)
    conforms_invocation(inv)
    assert inv["chatNotice"] == NOTICE
    assert inv["chatStopWords"] == WORDS


def test_invocation_carries_notice_first_only_when_true():
    inv = build_invocation(**_base(), chat_notice=NOTICE, chat_notice_first=True)
    conforms_invocation(inv)
    assert inv["chatNoticeFirst"] is True
    assert "chatNoticeFirst" not in build_invocation(**_base(), chat_notice=NOTICE)


def test_invocation_omits_both_when_unset():
    """Negative control: an older bot refuses the fields, so nothing ships unless the caller set it."""
    inv = build_invocation(**_base())
    assert "chatNotice" not in inv and "chatStopWords" not in inv


@pytest.mark.parametrize("platform, url", [
    ("teams", "https://teams.live.com/meet/9000000000000?p=abc"),
    ("zoom", "https://app.zoom.us/wc/join/123456789"),
])
def test_stop_words_where_the_chat_is_a_panel_ask_for_a_readable_chat_first(platform, url):
    """A bot from before the field reads no chat there: it refuses this invocation instead of joining."""
    launch = {**_base(), "platform": platform, "meeting_url": url}
    inv = build_invocation(**launch, chat_stop_words=WORDS)
    conforms_invocation(inv)
    assert inv["chatReadFirst"] is True and inv["chatStopWords"] == WORDS
    assert "chatReadFirst" not in build_invocation(**launch)
    assert "chatReadFirst" not in build_invocation(**_base(), chat_stop_words=WORDS)


def test_schema_refuses_an_overlong_stop_word():
    with pytest.raises(Exception):
        conforms_invocation(build_invocation(**_base(), chat_stop_words=["x" * 65]))


# ── route: POST /bots → the spawned bot's BOT_CONFIG ─────────────────────────────────────────────

def test_post_bots_forwards_chat_consent(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
        "chat_notice": NOTICE, "chat_notice_first": True, "chat_stop_words": WORDS})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["chatNotice"] == NOTICE and inv["chatStopWords"] == WORDS and inv["chatNoticeFirst"] is True
    assert repo._meetings[r.json()["id"]]["data"]["chat_notice_first"] is True


@pytest.mark.parametrize("meeting", [
    {"platform": "zoom", "meeting_url": "https://zoom.us/j/123456789", "native_meeting_id": "123456789"},
    {"platform": "teams", "meeting_url": "https://teams.live.com/meet/9000000000000?p=abc", "native_meeting_id": "9000000000000"},
])
def test_post_bots_where_the_chat_is_a_panel_takes_the_notice_and_the_stop_words(monkeypatch, meeting):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    client = _client(repo, runtime)
    ask = {**meeting, "chat_stop_words": WORDS}
    refused = client.post("/bots", headers=HEADERS, json={**ask, "chat_notice_first": True})
    assert refused.status_code == 422 and "needs a chat_notice" in refused.json()["detail"]
    assert runtime.specs == []
    r = client.post("/bots", headers=HEADERS, json={**ask, "chat_notice": NOTICE, "chat_notice_first": True})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["chatStopWords"] == WORDS and inv["chatReadFirst"] is True
    assert inv["chatNotice"] == NOTICE and inv["chatNoticeFirst"] is True


def test_post_bots_without_chat_consent_sends_neither(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert "chatNotice" not in inv and "chatStopWords" not in inv
    assert "chat_notice_first" not in repo._meetings[r.json()["id"]]["data"]


def test_post_bots_bad_chat_consent_is_422_and_spawns_nothing(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "chat_stop_words": "stop"})
    assert r.status_code == 422
    assert runtime.specs == []


@pytest.mark.parametrize("notice, words", [(NOTICE, None), (None, ["stop"])])
def test_an_official_source_cannot_tell_the_room_through_the_chat(notice, words):
    with pytest.raises(HTTPException) as refused:
        chat_consent_fields(notice, words, "google_meet", source="invented_source")
    assert refused.value.status_code == 422
    assert chat_consent_fields(None, None, "google_meet", source="invented_source") == (None, None)


async def test_a_continued_run_says_again_whether_the_notice_came_first():
    from vexa_meeting_api.bots.spawn import request_bot
    from vexa_meeting_api.meeting.record.projection import project_response_data

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    start = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", redis_url="r",
                 token_secret=SECRET, meeting_api_url="http://meeting-api:8080", chat_notice=NOTICE)
    first = await request_bot(repo, runtime, chat_notice_first=True, **start)
    assert first["data"]["chat_notice_first"] is True
    repo.set_status(first["id"], "completed")
    again = await request_bot(repo, runtime, continue_meeting=True, **start)
    assert again["id"] == first["id"] and not again["data"].get("chat_notice_first")


# ── leaving one person out ────────────────────────────────────────────────────────────────────────

OUT = {"chat_notice": "Write not me to be left out.", "chat_notice_first": True, "chat_leave_out_words": ["not me"]}


def _leave_out(value=("not me",), **changed):
    return chat_leave_out_field(list(value) if isinstance(value, tuple) else value, **{
        "platform": "google_meet", "notice_first": True, "stop_words": ["stop"], "recording": None, **changed})


def test_leave_out_is_off_unless_asked_for():
    assert _leave_out(None, platform="zoom", notice_first=None) is None
    assert _leave_out((" not me ",)) == ["not me"]
    assert _leave_out(recording=False) == ["not me"]


@pytest.mark.parametrize("changed", [
    {"value": []}, {"value": ["!"]}, {"platform": "jitsi"}, {"notice_first": None}, {"recording": True},
    {"stop_words": ["Not me"]}])
def test_leave_out_that_could_not_be_kept_is_422(changed):
    with pytest.raises(HTTPException) as e:
        _leave_out(**changed)
    assert e.value.status_code == 422


def test_leave_out_on_zoom_is_off_unless_the_server_switched_it_on(monkeypatch):
    for value in (None, "", "false"):
        monkeypatch.delenv("VEXA_ZOOM_LEAVE_OUT", raising=False)
        if value is not None:
            monkeypatch.setenv("VEXA_ZOOM_LEAVE_OUT", value)
        with pytest.raises(HTTPException) as e:
            _leave_out(platform="zoom")
        assert e.value.status_code == 422 and "not switched on on this server" in e.value.detail
        assert _leave_out() == ["not me"]             # Google Meet does not depend on it
    monkeypatch.setenv("VEXA_ZOOM_LEAVE_OUT", "true")
    assert _leave_out(platform="zoom") == ["not me"]
    for changed in ({"notice_first": None}, {"recording": True}, {"stop_words": ["Not me"]}, {"platform": "teams"}):
        with pytest.raises(HTTPException):
            _leave_out(**{"platform": "zoom", **changed})


ZOOM = {"platform": "zoom", "meeting_url": "https://zoom.us/j/123456789", "native_meeting_id": "123456789"}


@pytest.mark.parametrize("meeting", [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}, ZOOM])
def test_a_bot_that_leaves_people_out_records_and_tapes_nothing(monkeypatch, meeting):
    """A recording and a raw copy hold everybody's voice, whatever the deployment's defaults are."""
    monkeypatch.setenv("VEXA_ZOOM_LEAVE_OUT", "true")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.example.test")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("RECORDING_ENABLED", "true")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "true")
    runtime = FakeRuntimeClient()
    body = {**meeting, **OUT}
    answer = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json=body)
    assert answer.status_code == 201, answer.text
    invocation = json.loads(runtime.specs[-1]["env"]["VEXA_BOT_CONFIG"])
    conforms_invocation(invocation)
    assert invocation["chatLeaveOutWords"] == ["not me"]
    assert invocation["recordingEnabled"] is False and invocation["captureSignalEnabled"] is False
    assert "captureModes" not in invocation
    assert invocation.get("chatReadFirst") is (True if meeting is ZOOM else None)   # a chat in a panel has to be readable


async def test_a_meeting_whose_bot_leaves_people_out_keeps_the_mark_and_not_the_words():
    """The mark says only that somebody could be left out: a summary of the meeting is not made. It stays when a
    later bot of the meeting comes without leave-out words."""
    from vexa_meeting_api.bots.spawn import request_bot
    from vexa_meeting_api.meeting.record.projection import project_response_data

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    start = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", redis_url="r",
                 token_secret=SECRET, meeting_api_url="http://meeting-api:8080", chat_notice=OUT["chat_notice"])
    first = await request_bot(repo, runtime, chat_notice_first=True, chat_leave_out_words=["not me"], **start)
    assert first["data"]["chat_leave_out_words"] is True
    stored = repo._meetings[first["id"]]["data"]
    # The words stay only where a restarted bot reads them, which no reader is given.
    assert {k for k, v in stored.items() if "not me" in json.dumps(v)} <= {"meet_respawn"}
    for owner in (True, False):
        assert "not me" not in json.dumps(project_response_data(stored, viewer_is_owner=owner))
    repo.set_status(first["id"], "completed")
    again = await request_bot(repo, runtime, continue_meeting=True, **start)
    assert again["id"] == first["id"] and repo._meetings[first["id"]]["data"]["chat_leave_out_words"] is True


async def test_a_meeting_without_leave_out_words_has_no_mark():
    from vexa_meeting_api.bots.spawn import request_bot

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    made = await request_bot(repo, runtime, user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
                             redis_url="r", token_secret=SECRET, meeting_api_url="http://meeting-api:8080")
    assert "chat_leave_out_words" not in repo._meetings[made["id"]]["data"]
