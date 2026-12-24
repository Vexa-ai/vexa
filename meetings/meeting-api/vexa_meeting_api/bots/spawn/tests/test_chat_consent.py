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
from vexa_meeting_api.bots.spawn.request_options import chat_consent_fields, chat_notice_first_field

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


@pytest.mark.parametrize("platform", ["teams", "zoom"])
def test_a_platform_without_a_chat_sender_is_422(platform):
    """A caller that asked for the notice must not believe the room was told."""
    with pytest.raises(HTTPException) as e:
        chat_consent_fields(NOTICE, None, platform)
    assert e.value.status_code == 422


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

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    start = dict(user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij", redis_url="r",
                 token_secret=SECRET, meeting_api_url="http://meeting-api:8080", chat_notice=NOTICE)
    first = await request_bot(repo, runtime, chat_notice_first=True, **start)
    assert first["data"]["chat_notice_first"] is True
    repo.set_status(first["id"], "completed")
    again = await request_bot(repo, runtime, continue_meeting=True, **start)
    assert again["id"] == first["id"] and not again["data"].get("chat_notice_first")
