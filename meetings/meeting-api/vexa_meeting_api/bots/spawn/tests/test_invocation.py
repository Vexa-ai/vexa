"""The invocation and the workload spec of a start fit their sealed contracts and carry what was asked."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn import build_invocation, build_workload_spec, mint_meeting_token
from vexa_meeting_api.bots.spawn.invocation import conforms_invocation, conforms_workload_spec
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER


def test_invocation_conforms_to_invocation_v1():
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    inv = build_invocation(
        meeting_id=1, platform="google_meet",
        meeting_url="https://meet.google.com/abc-defg-hij", bot_name="VexaBot",
        token=token, native_meeting_id="abc-defg-hij", connection_id="conn-1",
        redis_url="redis://redis:6379/0",
    )
    conforms_invocation(inv)  # raises on non-conformance
    assert inv["platform"] == "google_meet"
    assert inv["connectionId"] == "conn-1"


def test_invocation_carries_stt_creds_when_provided():
    """The bot can only transcribe if the invocation carries the STT URL+token (the mock-bot/dashboard
    validation found these were dropped). When provided they ride the invocation; when not, they are
    omitted (None-stripped) and the bot joins+captures without transcribing."""
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    base = dict(meeting_id=1, platform="google_meet", meeting_url="https://meet.google.com/abc-defg-hij",
                bot_name="VexaBot", token=token, native_meeting_id="abc-defg-hij",
                connection_id="conn-1", redis_url="redis://redis:6379/0")
    inv = build_invocation(**base, transcription_service_url="https://transcription.vexa.ai",
                           transcription_service_token="tok-123")
    conforms_invocation(inv)
    assert inv["transcriptionServiceUrl"] == "https://transcription.vexa.ai"
    assert inv["transcriptionServiceToken"] == "tok-123"
    # absent → omitted, not null
    assert "transcriptionServiceUrl" not in build_invocation(**base)


# ── O-TEL-1 fixture collection: captureSignalEnabled end-to-end through the spawn ────────────────

_INV_BASE = dict(meeting_id=1, platform="google_meet",
                 meeting_url="https://meet.google.com/abc-defg-hij", bot_name="VexaBot",
                 native_meeting_id="abc-defg-hij", connection_id="conn-1",
                 redis_url="redis://redis:6379/0")


def test_invocation_carries_capture_signal_enabled_and_strips_only_none():
    """The kill switch travels as an explicit ``false``, not as an omission.

    ``build_invocation`` strips ``None`` — so an omitted flag would leave the bot on its own
    ``VEXA_CAPTURE_SIGNAL`` env default, which is exactly the wrong outcome for a spawn whose
    operator has just turned collection OFF. ``False`` is not ``None``, so it survives the strip;
    this pins that, because the day it stops being true nothing else would notice.
    """
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    base = dict(_INV_BASE, token=token)

    on = build_invocation(**base, capture_signal_enabled=True)
    conforms_invocation(on)
    assert on["captureSignalEnabled"] is True

    off = build_invocation(**base, capture_signal_enabled=False)
    conforms_invocation(off)
    assert off["captureSignalEnabled"] is False, "the kill switch must ride as false, not vanish"

    # Unset (the desktop / local composition root) → omitted, so the bot keeps its env default.
    assert "captureSignalEnabled" not in build_invocation(**base)


def test_invocation_tape_is_independent_of_recording_enabled():
    """A meeting nobody asked to record still yields a fixture — the two flags are orthogonal, and
    the sealed contract says so ("the transcript/recording paths are unaffected either way")."""
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    inv = build_invocation(**dict(_INV_BASE, token=token),
                           recording_enabled=False, capture_signal_enabled=True,
                           recording_upload_url="http://meeting-api:8080/internal/recordings/upload")
    conforms_invocation(inv)
    assert inv["recordingEnabled"] is False and inv["captureSignalEnabled"] is True
    # The tape rides the SAME upload endpoint the recording chunks use, so a non-recording spawn
    # still needs the URL — without it the bot has a tape and nowhere to put it.
    assert inv["recordingUploadUrl"].endswith("/internal/recordings/upload")


def test_invocation_carries_stt_model_when_provided():
    """#522: a validating OpenAI-compatible backend (Groq, vLLM) needs its served model id on
    every request. The deployment's choice rides the sealed invocation; absent → omitted, and
    the whisper client falls back to whisper-1 (today's wire)."""
    token = mint_meeting_token(1, USER, "google_meet", "abc-defg-hij", secret=SECRET, session_uid="conn-1")
    base = dict(meeting_id=1, platform="google_meet", meeting_url="https://meet.google.com/abc-defg-hij",
                bot_name="VexaBot", token=token, native_meeting_id="abc-defg-hij",
                connection_id="conn-1", redis_url="redis://redis:6379/0")
    inv = build_invocation(**base, transcription_model="whisper-large-v3-turbo")
    conforms_invocation(inv)
    assert inv["transcriptionModel"] == "whisper-large-v3-turbo"
    assert "transcriptionModel" not in build_invocation(**base)
    # the endpoint's owner is stated only when it is the customer's
    owned = build_invocation(**base, transcription_service_owner="customer")
    conforms_invocation(owned)
    assert owned["transcriptionServiceOwner"] == "customer"
    for owner in (None, "vexa"):
        assert "transcriptionServiceOwner" not in build_invocation(**base, transcription_service_owner=owner)


def test_workload_spec_conforms_to_runtime_v1():
    inv = build_invocation(
        meeting_id=1, platform="google_meet", meeting_url="https://meet.google.com/x",
        bot_name="VexaBot", token="t", native_meeting_id="x", connection_id="conn-1",
        redis_url="redis://redis:6379/0",
    )
    spec = build_workload_spec(workload_id="mtg-1-conn", invocation=inv,
                               callback_url="http://meeting-api:8080/runtime/callback")
    conforms_workload_spec(spec)
    assert spec["profile"] == "meeting-bot"
    # The invocation rides as the ONE BOT_CONFIG env var (12-factor).
    assert json.loads(spec["env"]["BOT_CONFIG"])["connectionId"] == "conn-1"


def test_a_bot_names_its_platform_for_its_sizing_only_when_asked_to(monkeypatch):
    """Off (the default), the spec is the one an older runtime accepts; on, it names the platform as its resourceClass."""
    inv = build_invocation(
        meeting_id=1, platform="teams", meeting_url="https://teams.microsoft.com/meet/1?p=x",
        bot_name="VexaBot", token="t", native_meeting_id="1", connection_id="conn-1",
        redis_url="redis://redis:6379/0",
    )
    monkeypatch.delenv("VEXA_BOT_RESOURCES_BY_PLATFORM", raising=False)
    assert "resourceClass" not in build_workload_spec(workload_id="mtg-1-conn", invocation=inv)
    for off in ("", "false", "0"):
        monkeypatch.setenv("VEXA_BOT_RESOURCES_BY_PLATFORM", off)
        assert "resourceClass" not in build_workload_spec(workload_id="mtg-1-conn", invocation=inv)
    monkeypatch.setenv("VEXA_BOT_RESOURCES_BY_PLATFORM", "true")
    spec = build_workload_spec(workload_id="mtg-1-conn", invocation=inv)
    conforms_workload_spec(spec)
    assert spec["resourceClass"] == "teams"


def _inv(platform: str = "google_meet") -> dict:
    return build_invocation(
        meeting_id=1, platform=platform, meeting_url="https://meet.google.com/abc-defg-hij",
        bot_name="VexaBot", token="t", native_meeting_id="abc-defg-hij", connection_id="conn-1",
        redis_url="redis://redis:6379/0",
    )


@pytest.mark.parametrize("platform", ["google_meet", "teams", "zoom"])
def test_the_test_room_users_bot_names_its_test_room_class(monkeypatch, platform):
    """VEXA_TEST_ROOM_USER_ID's bots name test_room_<platform>, whatever VEXA_BOT_RESOURCES_BY_PLATFORM says."""
    monkeypatch.setenv("VEXA_TEST_ROOM_USER_ID", "77")
    for by_platform in (None, "true", "false"):
        if by_platform is None:
            monkeypatch.delenv("VEXA_BOT_RESOURCES_BY_PLATFORM", raising=False)
        else:
            monkeypatch.setenv("VEXA_BOT_RESOURCES_BY_PLATFORM", by_platform)
        for uid in (77, "77"):
            spec = build_workload_spec(workload_id="mtg-1-conn", invocation=_inv(platform), user_id=uid)
            conforms_workload_spec(spec)
            assert spec["resourceClass"] == f"test_room_{platform}"


@pytest.mark.parametrize("test_room", [None, "", "77"])
def test_every_other_users_spec_is_unchanged(monkeypatch, test_room):
    """Unset, empty, or naming someone else: another user's spec is byte-identical to one built without it."""
    monkeypatch.delenv("VEXA_BOT_RESOURCES_BY_PLATFORM", raising=False)
    monkeypatch.delenv("VEXA_TEST_ROOM_USER_ID", raising=False)
    baseline = json.dumps(build_workload_spec(workload_id="mtg-1-conn", invocation=_inv(), user_id=5), sort_keys=True)
    if test_room is not None:
        monkeypatch.setenv("VEXA_TEST_ROOM_USER_ID", test_room)
    for uid in (5, None, 770, "7"):
        spec = build_workload_spec(workload_id="mtg-1-conn", invocation=_inv(), user_id=uid)
        assert json.dumps(spec, sort_keys=True) == baseline
        assert "resourceClass" not in spec
    monkeypatch.setenv("VEXA_BOT_RESOURCES_BY_PLATFORM", "true")
    assert build_workload_spec(workload_id="mtg-1-conn", invocation=_inv(), user_id=5)["resourceClass"] == "google_meet"


def test_meeting_token_roundtrips_under_secret():
    from vexa_meeting_api.doors.inbound.meeting_token import verify_meeting_token

    token = mint_meeting_token(42, USER, "google_meet", "abc", secret=SECRET, session_uid="conn-1")
    claims = verify_meeting_token(token, secret=SECRET)
    assert claims["meeting_id"] == 42
    assert claims["user_id"] == USER
    assert claims["scope"] == "transcribe:write"
