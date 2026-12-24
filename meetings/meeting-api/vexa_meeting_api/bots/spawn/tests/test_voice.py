"""A start can switch the bot's voice on, where the bots of the deployment have one (``VEXA_BOT_VOICE``)."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import conforms_invocation
from vexa_meeting_api.bots.spawn.tests.bots_client import bots_client, HEADERS, SECRET, USER


@pytest.fixture(autouse=True)
def _bots_have_a_voice(monkeypatch):
    monkeypatch.setenv("VEXA_BOT_VOICE", "true")


def _spawn_voice(monkeypatch, extra: dict):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = bots_client(repo, runtime).post(
        "/bots", headers=HEADERS,
        json={"platform": "google_meet", "native_meeting_id": "voice-bot", **extra})
    return r, repo, runtime


def test_post_bots_voice_agent_enabled_arms_the_invocation_and_the_row(monkeypatch):
    r, repo, runtime = _spawn_voice(monkeypatch, {"voice_agent_enabled": True})

    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["voiceAgentEnabled"] is True
    conforms_invocation(inv)
    (row,) = repo._meetings.values()
    assert row["data"]["voice_agent_enabled"] is True


@pytest.mark.parametrize("extra", [{}, {"voice_agent_enabled": None}, {"voice_agent_enabled": False}])
def test_post_bots_without_the_voice_flag_carries_none(monkeypatch, extra):
    r, repo, runtime = _spawn_voice(monkeypatch, extra)

    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert "voiceAgentEnabled" not in inv
    (row,) = repo._meetings.values()
    assert "voice_agent_enabled" not in row["data"]


@pytest.mark.parametrize("value", [None, "", "false"])
def test_without_a_voice_the_start_is_accepted_and_the_bot_is_not_armed(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("VEXA_BOT_VOICE")
    else:
        monkeypatch.setenv("VEXA_BOT_VOICE", value)

    r, repo, runtime = _spawn_voice(monkeypatch, {"voice_agent_enabled": True})

    assert r.status_code == 201, r.text
    (spec,) = runtime.specs
    assert "voiceAgentEnabled" not in spec["env"]["BOT_CONFIG"]
    (row,) = repo._meetings.values()
    assert "voice_agent_enabled" not in row["data"]


@pytest.mark.parametrize("value", ["yes", 1, "true", [True]])
def test_post_bots_voice_agent_enabled_must_be_a_boolean(monkeypatch, value):
    r, _, runtime = _spawn_voice(monkeypatch, {"voice_agent_enabled": value})

    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "voice_agent_enabled must be true or false"
    assert runtime.specs == []


async def test_a_continued_run_carries_its_own_voice_not_the_previous_runs(monkeypatch):
    from vexa_meeting_api.bots.spawn import bot_context

    async def no_context(_user_id):
        return {}

    monkeypatch.setattr(bot_context, "fetch_bot_context", no_context)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    kw = dict(user_id=USER, platform="google_meet", native_meeting_id="continued-voice",
              redis_url="redis://redis:6379/0", token_secret=SECRET)
    first = await request_bot(repo, runtime, voice_agent_enabled=True, **kw)
    assert repo._meetings[first["id"]]["data"]["voice_agent_enabled"] is True

    repo.set_status(first["id"], "completed")
    await request_bot(repo, runtime, continue_meeting=True, **kw)

    assert repo._meetings[first["id"]]["data"].get("voice_agent_enabled") is not True
    assert "voiceAgentEnabled" not in json.loads(runtime.specs[-1]["env"]["BOT_CONFIG"])


async def test_without_a_voice_a_continued_meeting_is_not_armed(monkeypatch):
    from vexa_meeting_api.bots.spawn import bot_context

    async def no_context(_user_id):
        return {}

    monkeypatch.setattr(bot_context, "fetch_bot_context", no_context)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    kw = dict(user_id=USER, platform="google_meet", native_meeting_id="continued-voice", voice_agent_enabled=True,
              redis_url="redis://redis:6379/0", token_secret=SECRET)
    first = await request_bot(repo, runtime, **kw)
    assert json.loads(runtime.specs[-1]["env"]["BOT_CONFIG"])["voiceAgentEnabled"] is True

    repo.set_status(first["id"], "completed")
    monkeypatch.delenv("VEXA_BOT_VOICE")
    await request_bot(repo, runtime, continue_meeting=True, **kw)

    assert len(runtime.specs) == 2
    assert "voiceAgentEnabled" not in runtime.specs[-1]["env"]["BOT_CONFIG"]
    assert repo._meetings[first["id"]]["data"].get("voice_agent_enabled") is not True
