"""Which speech-to-text service a start uses: the person's saved one, or the deployment's."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import DuplicateMeeting, request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER


async def test_request_bot_configured_transcription_backend_overrides_env(monkeypatch):
    """A backend configured in Settings (resolved by admin-api's bot-context: user pref >
    platform setting) rides the invocation INSTEAD of the process env — including the token:
    the env token belongs to the ENV backend, never to a user-supplied endpoint."""
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-env")

    async def fake_resolve(user_id):
        assert user_id == USER
        return {"transcription": {"url": "https://stt-mine.example.com",
                                  "provider": "customer"}}

    monkeypatch.setenv("TRANSCRIPTION_MODEL", "env-model")

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionServiceUrl"] == "https://stt-mine.example.com"
    assert "transcriptionServiceToken" not in inv  # env token does NOT leak to the custom backend
    assert "transcriptionModel" not in inv  # env model names the ENV backend's model — same rule
    assert inv["transcriptionServiceOwner"] == "customer"  # the bot holds it to the outbound guard
    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "customer"


async def test_request_bot_configured_transcription_model_rides_invocation(monkeypatch):
    """A customer-configured STT backend that carries a `model` in the bot-context rides the
    invocation with it, as the deployment's own backend does with TRANSCRIPTION_MODEL (#1338)."""
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-env")
    monkeypatch.setenv("TRANSCRIPTION_MODEL", "env-model")

    # admin-api resolves the customer backend and carries its served model id
    async def fake_resolve(user_id):
        assert user_id == USER
        return {"transcription": {"url": "https://stt-mine.example.com",
                                 "model": "customer-stt-model",
                                 "provider": "customer"}}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionServiceUrl"] == "https://stt-mine.example.com"
    # the customer backend's model must ride the invocation (not the env model, not dropped)
    assert inv["transcriptionModel"] == "customer-stt-model"
    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "customer"


async def test_request_bot_env_transcription_stays_without_settings(monkeypatch):
    """No configured backend (unset ADMIN_API_URL / nothing stored) → the pre-Settings env path,
    unchanged."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-env")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)

    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionServiceUrl"] == "https://stt-env.vexa.ai"
    assert inv["transcriptionServiceToken"] == "tok-env"
    assert "transcriptionServiceOwner" not in inv  # the deployment's own endpoint: not held to the guard
    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "vexa"


async def test_request_bot_disabled_transcription_freezes_none_provider(monkeypatch):
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_URL", raising=False)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_TOKEN", raising=False)
    monkeypatch.delenv("ADMIN_API_URL", raising=False)

    repo = InMemoryMeetingRepo()
    await request_bot(
        repo,
        FakeRuntimeClient(),
        user_id=USER,
        platform="google_meet",
        native_meeting_id="disabled-tx",
        transcribe_enabled=False,
        redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )

    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "none"


async def test_request_bot_disabled_transcription_ignores_configured_provider(monkeypatch):
    from vexa_meeting_api.bots.spawn import bot_context

    async def fake_resolve(_user_id):
        return {"transcription": {"url": "https://stt-mine.example.com",
                                  "provider": "customer"}}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)
    repo = InMemoryMeetingRepo()
    await request_bot(
        repo,
        FakeRuntimeClient(),
        user_id=USER,
        platform="google_meet",
        native_meeting_id="disabled-configured-tx",
        transcribe_enabled=False,
        redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )

    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "none"


async def test_request_bot_does_not_guess_provider_for_legacy_settings_response(monkeypatch):
    """A mixed-version identity response may have a URL but no provenance.

    The spawn may proceed for compatibility, but billing provenance must remain unresolved:
    inferring from the URL would turn an unknown customer endpoint into a Vexa charge.
    """
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")

    async def fake_resolve(user_id):
        return {"transcription": {"url": "https://legacy-settings.example.com"}}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)
    repo = InMemoryMeetingRepo()
    await request_bot(
        repo,
        FakeRuntimeClient(),
        user_id=USER,
        platform="google_meet",
        native_meeting_id="legacy-provider",
        redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )

    row = next(iter(repo._meetings.values()))
    assert "transcription_provider" not in row["data"]


async def test_continue_meeting_refreezes_provider_for_the_new_session(monkeypatch):
    from vexa_meeting_api.bots.spawn import bot_context

    selected = {"provider": "customer"}

    async def fake_resolve(_user_id):
        return {"transcription": {
            "url": "https://configured.example.com",
            "provider": selected["provider"],
        }}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    first = await request_bot(
        repo,
        runtime,
        user_id=USER,
        platform="google_meet",
        native_meeting_id="continued-provider",
        redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )
    assert repo._meetings[first["id"]]["data"]["transcription_provider"] == "customer"

    repo.set_status(first["id"], "completed")
    selected["provider"] = "vexa"
    await request_bot(
        repo,
        runtime,
        user_id=USER,
        platform="google_meet",
        native_meeting_id="continued-provider",
        continue_meeting=True,
        redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )

    assert repo._meetings[first["id"]]["data"]["transcription_provider"] == "vexa"


async def test_continue_meeting_never_reopens_an_artifact_deletion_tombstone(monkeypatch):
    """A deletion-pending/completed terminal row is immutable lifecycle evidence, not a row the
    continue path may reopen while storage erasure is in progress or after it completes."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    first = await request_bot(
        repo, runtime, user_id=USER, platform="google_meet",
        native_meeting_id="deleted-artifact-row", redis_url="redis://redis:6379/0",
        token_secret=SECRET,
    )
    repo.set_status(first["id"], "completed")
    repo._meetings[first["id"]]["data"]["artifact_deletion"] = {"state": "pending"}
    with pytest.raises(DuplicateMeeting):
        await repo.reopen_meeting(meeting_id=first["id"], user_id=first["user_id"])

    continued = await request_bot(
        repo, runtime, user_id=USER, platform="google_meet",
        native_meeting_id="deleted-artifact-row", continue_meeting=True,
        redis_url="redis://redis:6379/0", token_secret=SECRET,
    )

    assert continued["id"] != first["id"]
    assert repo._meetings[first["id"]]["status"] == "completed"
    assert first["id"] not in repo.reopened


async def test_request_bot_env_transcription_model_rides_invocation(monkeypatch):
    """#522 V1: ``TRANSCRIPTION_MODEL`` set on the deployment reaches every bot's invocation;
    unset → the field is omitted and the whisper client sends whisper-1 (today's wire)."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt-env.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-env")
    monkeypatch.delenv("ADMIN_API_URL", raising=False)

    monkeypatch.setenv("TRANSCRIPTION_MODEL", "whisper-large-v3-turbo")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionModel"] == "whisper-large-v3-turbo"

    monkeypatch.delenv("TRANSCRIPTION_MODEL", raising=False)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="abc-defg-hij", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert "transcriptionModel" not in inv
