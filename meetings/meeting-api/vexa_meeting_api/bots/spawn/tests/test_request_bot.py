"""bot_spawn — the POST /bots core flow (invocation.v1 + runtime.v1, eager MeetingSession).

Drives the SHIPPED ``request_bot`` / ``build_router`` over the in-memory fakes, OFFLINE (no DB, no
runtime kernel): the invocation + workload spec conform to the sealed contracts, the MeetingSession
is eager-created keyed by the bot's connectionId, and the quota / dedup seams surface 429 / 409.
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import (
    DuplicateMeeting,
    QuotaExceeded,
    SpawnFailed,
    build_invocation,
    build_router,
    build_workload_spec,
    mint_meeting_token,
    request_bot,
)
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import conforms_invocation, conforms_workload_spec

SECRET = "test-admin-token"
USER = 7
HEADERS = {"x-user-id": str(USER)}


# ── unit: invocation + workload spec conform to the sealed contracts ─────────────────────────────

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


# ── flow: request_bot eager-creates the session + writes the container back ──────────────────────

async def test_request_bot_eager_creates_session_and_spawns(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    meeting = await request_bot(
        repo, runtime, user_id=USER, platform="google_meet",
        native_meeting_id="abc-defg-hij", bot_name="VexaBot",
        redis_url="redis://redis:6379/0", meeting_api_url="http://meeting-api:8080",
        token_secret=SECRET,
    )
    assert meeting["status"] == "requested"
    assert meeting["bot_container_id"] == runtime.specs[0]["workloadId"]
    # The eager MeetingSession is keyed by the bot's connectionId.
    assert len(repo.sessions) == 1
    spawned = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert repo.sessions[0]["session_uid"] == spawned["connectionId"]


async def test_fresh_spawn_purges_transcript_stream_but_continue_does_not(monkeypatch):
    """A FRESH meeting must start on an EMPTY transcript stream, so a reused row id (e.g. after a DB
    id-sequence reset without a redis flush) can't carry a prior generation's session_end → the
    terminal showing "Meeting ended" before the first word. The injected purge fires with the new row
    id on a fresh insert, and NOT on continue_meeting (which intentionally keeps the reused stream)."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    purged: list[int] = []

    async def _purge(mid):
        purged.append(mid)

    kw = dict(redis_url="r", token_secret=SECRET, meeting_api_url="http://meeting-api:8080",
              transcript_stream_purge=_purge)

    first = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                              native_meeting_id="abc-defg-hij", **kw)
    assert purged == [first["id"]]            # fresh insert → the NEW row's stream is purged

    # the meeting completes; a CONTINUED bot reuses the SAME row and must NOT purge (keeps continuity)
    repo.set_status(first["id"], "completed")
    purged.clear()
    second = await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                               native_meeting_id="abc-defg-hij", continue_meeting=True, **kw)
    assert second["id"] == first["id"]
    assert purged == []                       # continue_meeting KEEPS the reused row's stream


def test_iso_utc_marks_naive_utc_with_z():
    # Meeting time columns are naive but hold UTC. Serializing must emit a Z marker so a browser
    # parses it as UTC and renders local — a bare isoformat is read as LOCAL (the 6h-skew bug).
    from datetime import datetime, timezone

    from vexa_meeting_api.bots.spawn.sql.meeting_rows import _iso_utc

    assert _iso_utc(datetime(2026, 7, 20, 1, 0, 0)) == "2026-07-20T01:00:00Z"
    assert _iso_utc(datetime(2026, 7, 20, 1, 0, 0, tzinfo=timezone.utc)) == "2026-07-20T01:00:00Z"
    assert _iso_utc(None) is None


async def test_request_bot_dedup_raises(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    from vexa_meeting_api.bots.spawn import DuplicateMeeting

    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient()
    kw = dict(user_id=USER, platform="google_meet", native_meeting_id="dup",
              redis_url="r", token_secret=SECRET)
    await request_bot(repo, runtime, **kw)
    with pytest.raises(DuplicateMeeting):
        await request_bot(repo, runtime, **kw)


async def test_request_bot_quota_propagates(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(quota_exceeded=True)
    with pytest.raises(QuotaExceeded):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="x", redis_url="r", token_secret=SECRET)


# ── #718: a workload DEAD AT START is refused, the row is failed with the reason, no `requested` lingers
async def test_request_bot_dead_on_arrival_fails_the_row(monkeypatch):
    """C2: the kernel answers 201 but with a workload that never started (state=stopped/start_failed).
    ``create_workload`` catches the dead body → ``SpawnFailed``; ``request_bot`` marks the meeting
    row ``failed`` with the reason so NO ``requested`` row remains.

    Negative control (the bug): before the fix the dead 201 sailed through, the row stayed
    ``requested``, and the reaper flipped it reason-less 5 minutes later."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(dead_on_arrival=True)
    with pytest.raises(SpawnFailed) as ei:
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="dead", redis_url="r", token_secret=SECRET)
    # exactly one row, and it is FAILED with the reason — not a lingering `requested`.
    rows = list(repo._meetings.values())
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "failed"
    assert row["data"]["completion_reason"] == "start_failed"
    assert row["data"]["failure_reason"] == str(ei.value)
    assert runtime.specs[0]["workloadId"] in str(ei.value)
    assert [s["meeting_id"] for s in repo.sessions] == [row["id"]], "the session row is committed before the spawn"


async def test_request_bot_spawnfailed_fails_the_row(monkeypatch):
    """The same row-failing discipline on the runtime-error path (create_workload raises SpawnFailed,
    e.g. a non-201 from the kernel): the row is failed, not left ``requested``."""
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo = InMemoryMeetingRepo()
    runtime = FakeRuntimeClient(fail=True)
    with pytest.raises(SpawnFailed):
        await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                          native_meeting_id="boom", redis_url="r", token_secret=SECRET)
    assert list(repo._meetings.values())[0]["status"] == "failed"


# ── route: POST /bots maps outcomes onto HTTP status ─────────────────────────────────────────────

def _client(repo=None, runtime=None):
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(build_router(repo or InMemoryMeetingRepo(), runtime or FakeRuntimeClient()))
    return TestClient(app)


def test_post_bots_201(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    client = _client()
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "requested"


def _test_room_env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    monkeypatch.delenv("VEXA_BOT_RESOURCES_BY_PLATFORM", raising=False)
    monkeypatch.setenv("VEXA_TEST_ROOM_USER_ID", "77")


def test_post_bots_names_the_test_room_class_for_the_authenticated_test_room_user(monkeypatch):
    """The class follows the identity the gateway resolved from the API key (x-user-id), end to end."""
    _test_room_env(monkeypatch)
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post("/bots", headers={"x-user-id": "77"},
                                      json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert runtime.specs[0]["resourceClass"] == "test_room_google_meet"


BODY_TRIES = (
    {"resourceClass": "test_room_google_meet"},
    {"resource_class": "test_room_google_meet"},
    {"user_id": 77},
    {"userId": "77"},
    {"test_room": True},
    {"bot_config": {"resourceClass": "test_room_google_meet"}},
)
HEADER_TRIES = (
    {"x-vexa-test-room-user-id": "77"},
    {"x-test-room": "true"},
    {"x-resource-class": "test_room_google_meet"},
)


@pytest.mark.parametrize("body", BODY_TRIES)
def test_a_customer_cannot_pick_the_test_room_class_from_the_body(monkeypatch, body):
    _test_room_env(monkeypatch)
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post("/bots", headers=HEADERS,
                                      json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij", **body})
    # Refused outright or spawned as an ordinary bot: never a test-room spec.
    assert all("resourceClass" not in spec for spec in runtime.specs), runtime.specs
    assert r.status_code in (201, 400, 422), r.text


@pytest.mark.parametrize("extra", HEADER_TRIES)
def test_a_customer_cannot_pick_the_test_room_class_from_a_header(monkeypatch, extra):
    _test_room_env(monkeypatch)
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post("/bots", headers={**HEADERS, **extra},
                                      json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert "resourceClass" not in runtime.specs[0]


def test_post_bots_forwards_automatic_leave_to_invocation(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post(
        "/bots", headers=HEADERS,
        json={
            "platform": "google_meet", "native_meeting_id": "silence-window",
            "automatic_leave": {
                "max_wait_for_admission": 321_000,
                "max_time_left_alone": 12_345,
                "everyone_left_timeout": 99_999,
                "no_one_joined_timeout": 45_000,
            },
        },
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"] == {
        "waitingRoomTimeout": 321_000,
        "everyoneLeftTimeout": 12_345,
        "noOneJoinedTimeout": 45_000,
    }


@pytest.mark.parametrize("asked, given", [(21_600_000, "21600000"), (2**40, str(2**31 - 1 - 1_800_000)), (None, None)])
def test_max_bot_time_reaches_the_bot_as_its_longest_active_time(monkeypatch, asked, given):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={"platform": "google_meet", "native_meeting_id": "long-meeting",
              "automatic_leave": {"max_bot_time": asked, "max_wait_for_admission": 321_000}},
    )
    assert r.status_code == 201, r.text
    env = runtime.specs[0]["env"]
    assert env.get("BOT_MAX_ACTIVE_MS") == given
    assert json.loads(env["BOT_CONFIG"])["automaticLeave"] == {"waitingRoomTimeout": 321_000}


@pytest.mark.parametrize("asked", [0, -1, "3600000", True])
def test_a_max_bot_time_that_is_no_length_of_time_is_refused(monkeypatch, asked):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "long-meeting",
                             "automatic_leave": {"max_bot_time": asked}})
    assert r.status_code == 422 and "max_bot_time" in r.text


def test_post_bots_legacy_everyone_left_alias_still_works(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={
            "platform": "google_meet", "native_meeting_id": "legacy-window",
            "automatic_leave": {"everyone_left_timeout": 23_456},
        },
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"]["everyoneLeftTimeout"] == 23_456


def test_post_bots_omits_everyone_left_when_not_explicit(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={"platform": "google_meet", "native_meeting_id": "module-default"},
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"] == {"waitingRoomTimeout": 900_000}


def test_post_bots_lobby_budget_default_is_fifteen_minutes(monkeypatch):
    """#1208 — the deployment default the spawn ISSUES, with no caller opinion: 900s."""
    monkeypatch.delenv("VEXA_LOBBY_BUDGET_S", raising=False)
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={"platform": "google_meet", "native_meeting_id": "lobby-default"},
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"]["waitingRoomTimeout"] == 900_000


def test_post_bots_lobby_budget_honours_the_env_override(monkeypatch):
    """``VEXA_LOBBY_BUDGET_S`` configures the issued deadline — read per request, not frozen at
    import, so a deploy value takes effect without a code change."""
    monkeypatch.setenv("VEXA_LOBBY_BUDGET_S", "1200")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={"platform": "google_meet", "native_meeting_id": "lobby-env"},
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"]["waitingRoomTimeout"] == 1_200_000


def test_lobby_budget_ignores_unusable_env_values(monkeypatch):
    """A blank, unparseable or non-positive override falls back to the default rather than issuing a
    zero-second deadline — a bot given a zero budget gives up before it has knocked."""
    from vexa_meeting_api.bots.spawn.request_options import lobby_budget_ms

    for bad in ("", "   ", "not-a-number", "0", "-5"):
        monkeypatch.setenv("VEXA_LOBBY_BUDGET_S", bad)
        assert lobby_budget_ms() == 900_000, bad


def test_explicit_max_wait_for_admission_still_beats_the_env_default(monkeypatch):
    """The caller's own opinion wins over the deployment default — the env only fills the gap."""
    monkeypatch.setenv("VEXA_LOBBY_BUDGET_S", "900")
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post(
        "/bots", headers=HEADERS,
        json={
            "platform": "google_meet", "native_meeting_id": "lobby-explicit",
            "automatic_leave": {"max_wait_for_admission": 45_000},
        },
    )
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["automaticLeave"]["waitingRoomTimeout"] == 45_000


def test_post_bots_rejects_invalid_automatic_leave_timeout(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    r = _client().post(
        "/bots", headers=HEADERS,
        json={
            "platform": "google_meet", "native_meeting_id": "bad-window",
            "automatic_leave": {"max_time_left_alone": 0},
        },
    )
    assert r.status_code == 422
    assert "positive integer" in r.text


def test_post_bots_409_on_duplicate(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    client = _client(repo, runtime)
    body = {"platform": "google_meet", "native_meeting_id": "dup"}
    assert client.post("/bots", headers=HEADERS, json=body).status_code == 201
    assert client.post("/bots", headers=HEADERS, json=body).status_code == 409


def test_post_bots_429_on_quota(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    client = _client(runtime=FakeRuntimeClient(quota_exceeded=True))
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "x"})
    assert r.status_code == 429


def test_post_bots_502_when_workload_dead_on_arrival(monkeypatch):
    """Route level (#718 A1): a workload dead at start → POST /bots is 502 with a reference, and the
    meeting row is ``failed`` (NOT a lingering ``requested`` that would 409 the user's retry)."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient(dead_on_arrival=True)
    client = _client(repo, runtime)
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "dead-201"})
    assert r.status_code == 502, f"a dead-at-start spawn must not 201; got {r.status_code}"
    assert runtime.specs[0]["workloadId"] in r.json()["detail"]
    rows = list(repo._meetings.values())
    assert len(rows) == 1 and rows[0]["status"] == "failed"


def test_post_bots_401_without_identity(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    client = _client()
    r = client.post("/bots", json={"platform": "google_meet", "native_meeting_id": "x"})
    assert r.status_code == 401


def test_post_bots_transcribe_without_stt_fails_loud(monkeypatch):
    """No env TRANSCRIPTION_SERVICE_URL and no Settings backend → 503 when transcribe_enabled."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_URL", raising=False)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_TOKEN", raising=False)
    client = _client()
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "no-stt"})
    assert r.status_code == 503
    assert "transcription is not set up on this server" in r.text


def test_post_bots_transcribe_with_settings_stt_passes(monkeypatch):
    """Settings-configured backend (monkeypatched bot-context) → spawn proceeds."""
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)

    async def fake_resolve(user_id):
        return {"transcription": {"url": "https://stt-settings.example.com",
                                  "provider": "customer"}}

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_resolve)

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    client = _client(repo, runtime)
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "settings-stt"})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionServiceUrl"] == "https://stt-settings.example.com"
    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "customer"


# ── Settings → transcription backend: the configured STT (user pref > platform) beats the env ────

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


# ── route: meeting_url passthrough is SSRF-validated at entry (jitsi/zoom, TAKE on #543) ─────────
#
# platform=jitsi (and zoom) carries an arbitrary caller URL straight to the bot's browser.
# The route now 422s non-https, IP-literal, and localhost URLs; a real hostname deployment
# is the negative control that proves the guard discriminates.

def test_post_bots_jitsi_http_url_422(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "jitsi", "native_meeting_id": "Room",
                             "meeting_url": "http://meet.example.org/Room"})
    assert r.status_code == 422, r.text
    assert "https" in r.json()["detail"]


def test_post_bots_jitsi_private_ip_url_422(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "jitsi", "native_meeting_id": "Room",
                             "meeting_url": "https://10.0.0.5/Room"})
    assert r.status_code == 422, r.text
    assert "IP literal" in r.json()["detail"]


def test_post_bots_jitsi_localhost_and_ipv6_422(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    client = _client()
    for bad in ("https://localhost/Room", "https://foo.localhost/Room", "https://[::1]/Room",
                "https://169.254.169.254/Room"):
        r = client.post("/bots", headers=HEADERS,
                        json={"platform": "jitsi", "native_meeting_id": "Room",
                              "meeting_url": bad})
        assert r.status_code == 422, f"{bad}: {r.status_code} {r.text}"


def test_post_bots_jitsi_hostname_url_accepted(monkeypatch):
    """Negative control: a real https hostname deployment sails through the guard → 201."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "jitsi", "native_meeting_id": "Room",
                             "meeting_url": "https://meet.example.org/room"})
    assert r.status_code == 201, r.text


def test_post_bots_zoom_shares_meeting_url_guard(monkeypatch):
    """The zoom passthrough rides the SAME validator (one shared entry-point guard)."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _client().post("/bots", headers=HEADERS,
                       json={"platform": "zoom", "native_meeting_id": "123456",
                             "meeting_url": "https://192.168.1.10/j/123456"})
    assert r.status_code == 422, r.text


# ── route: meeting_url-only bodies derive the addressing key, or refuse typed (#792) ─────────────
#
# api.v1's `meeting_url` description promises: "When provided without native_meeting_id, the URL is
# parsed to extract platform, native_meeting_id, and passcode automatically." A url-only body must
# therefore yield an ADDRESSABLE meeting (id derived via collector.meeting_link.parse_meeting_url)
# or a typed 422 — never a 201 persisting native_meeting_id='' (the unaddressable orphan).

def _spawn_env(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")


def test_post_bots_url_only_derives_native_id(monkeypatch):
    """Row 1: platform + meeting_url, no native id → 201 with the id derived from the URL."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "google_meet",
                                 "meeting_url": "https://meet.google.com/abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert r.json()["native_meeting_id"] == "abc-defg-hij"
    row = repo._meetings[1]
    assert row["native_meeting_id"] == "abc-defg-hij"


def test_post_bots_url_only_meeting_is_stop_addressable(monkeypatch):
    """Row 2: a url-only spawn can be stopped via DELETE /bots/{platform}/{derived_id}."""
    from fastapi import FastAPI

    from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher, build_stop_router

    _spawn_env(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    app = FastAPI()
    app.include_router(build_router(repo, runtime))
    app.include_router(build_stop_router(repo, InMemoryCommandPublisher(), runtime))
    client = TestClient(app)
    assert client.post("/bots", headers=HEADERS,
                       json={"platform": "google_meet",
                             "meeting_url": "https://meet.google.com/abc-defg-hij"}).status_code == 201
    r = client.delete("/bots/google_meet/abc-defg-hij", headers=HEADERS)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "stopping"


def test_post_bots_underivable_url_422_no_row(monkeypatch):
    """Row 3: https URL that passes the SSRF guard but yields no id → typed 422, nothing persisted."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "google_meet",
                                 "meeting_url": "https://example.com/not-a-meet-link"})
    assert r.status_code == 422, r.text
    assert "native_meeting_id" in r.json()["detail"]
    assert repo._meetings == {}  # never persist the '' orphan


def test_post_bots_url_only_no_platform_derives_both(monkeypatch):
    """Row 4: the report's literal body — meeting_url alone → platform AND id derived."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"meeting_url": "https://meet.google.com/abc-defg-hij"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["platform"] == "google_meet"
    assert body["native_meeting_id"] == "abc-defg-hij"


def test_post_bots_platform_url_mismatch_422(monkeypatch):
    """Row 5: supplied platform disagrees with the URL-derived one → 422 naming both."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "teams",
                                 "meeting_url": "https://meet.google.com/abc-defg-hij"})
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert "teams" in detail and "google_meet" in detail
    assert repo._meetings == {}


def test_post_bots_url_only_jitsi_derives_room(monkeypatch):
    """F2: jitsi derivation accepted — the room (+host scope) becomes the native id, URL rides along."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"meeting_url": "https://meet.example.org/daily"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["platform"] == "jitsi"
    assert body["native_meeting_id"] == "daily@meet.example.org"


def test_post_bots_url_only_derives_passcode(monkeypatch):
    """F4: the contract sentence also promises passcode extraction — zoom ?pwd= rides into the
    invocation when the body carries none."""
    _spawn_env(monkeypatch)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post("/bots", headers=HEADERS,
                                    json={"meeting_url": "https://us02web.zoom.us/j/1234567890?pwd=sEcReT123"})
    assert r.status_code == 201, r.text
    assert r.json()["native_meeting_id"] == "1234567890"
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["passcode"] == "sEcReT123"


def test_post_bots_explicit_native_id_unchanged_by_url(monkeypatch):
    """Row 6 companion: an explicit native_meeting_id is NEVER overridden by the URL (derivation
    only fills the gap; the valid 0.12 body is byte-identical)."""
    _spawn_env(monkeypatch)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS,
                           json={"platform": "google_meet", "native_meeting_id": "xyz-explicit-id",
                                 "meeting_url": "https://meet.google.com/abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert repo._meetings[1]["native_meeting_id"] == "xyz-explicit-id"


# ── #816 hardening: a non-spawnable platform is refused typed, BEFORE any DB write ──────────────
# api.v1 seals MORE platforms than invocation.v1 (`browser_session` — a provisioning workload, not
# a meeting bot). With a meeting_url attached, such a request used to pass the constructibility
# guard, WRITE its `requested` row, then die inside build_invocation's sealed-schema validation:
# a 500 plus an orphaned active row that 409'd the user's retry on the dedup guard.


def test_browser_session_with_url_is_422_and_writes_no_row(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS, json={
        "platform": "browser_session",
        "native_meeting_id": "bs-deadbeef",
        "meeting_url": "https://internal.example/browser-session",
    })
    assert r.status_code == 422, f"{r.status_code} {r.text}"
    detail = r.json()["detail"]
    assert "browser_session" in detail and "816" in detail, (
        f"the refusal must name the tracked restoration, got: {detail}"
    )
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"

    # And the retry is NOT poisoned: an ordinary meeting on the same repo still spawns.
    ok = _client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "after-refusal",
    })
    assert ok.status_code == 201, ok.text


def test_spawnable_platforms_is_the_sealed_invocation_enum():
    """SSOT: the router's refusal set is READ from the sealed invocation.v1 schema, so it can
    never drift from what build_invocation will actually accept."""
    from vexa_meeting_api.bots.spawn.invocation import SPAWNABLE_PLATFORMS, _INVOCATION_SCHEMA

    assert SPAWNABLE_PLATFORMS == frozenset(_INVOCATION_SCHEMA["$defs"]["Platform"]["enum"])
    assert "browser_session" not in SPAWNABLE_PLATFORMS


def test_native_meeting_id_over_column_length_is_422_not_500(monkeypatch):
    """#843: `platform_specific_id` is varchar(255). An over-long id used to sail past this
    boundary and die at the INSERT on asyncpg's StringDataRightTruncationError — a 500 ~5.6s in,
    observed in production. It must be refused HERE, typed, and write no row."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "A" * 20000,
    })
    assert r.status_code == 422, f"expected typed refusal, got {r.status_code} {r.text}"
    detail = r.json()["detail"]
    assert "255" in detail, f"the refusal must name the limit, got: {detail}"
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_native_meeting_id_with_nul_byte_is_422_not_500(monkeypatch):
    """#843: a NUL byte reaches Postgres as an invalid text value and 500s at the INSERT."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc" + chr(0) + "def",
    })
    assert r.status_code == 422, f"expected typed refusal, got {r.status_code} {r.text}"
    assert "control" in r.json()["detail"].lower(), r.text
    assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_native_meeting_id_bounds_do_not_validate_SHAPE(monkeypatch):
    """NEGATIVE CONTROL — the guard bounds length/bytes and URL-structural chars ONLY, never the
    id's SEMANTIC shape.

    Production evidence: a bare-numeric Teams id (the dial-in kind) transcribed a real meeting
    (24368, 67 segments) while another of the SAME shape failed. Shape does not predict success,
    so a format rule would refuse working meetings. The Teams thread-id form
    (`19:…@thread.v2` — `: @ . _ -`) and Meet dash-codes must all still spawn; only URL-structural
    chars are refused (see #892 test below)."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    for odd_but_legal in (
        "123456789012", "abc-defg-hij", "x", "A" * 255,
        "19:meeting_AbC-dEf_123@thread.v2",  # Teams thread id: `:@._-` must survive the #892 guard
    ):
        repo = InMemoryMeetingRepo()
        r = _client(repo).post("/bots", headers=HEADERS, json={
            "platform": "google_meet", "native_meeting_id": odd_but_legal,
        })
        assert r.status_code == 201, f"{odd_but_legal!r} was refused: {r.status_code} {r.text}"


def test_native_meeting_id_with_url_chars_is_422_not_join_failure(monkeypatch):
    """#892: a `native_meeting_id` carrying URL-structural chars (a Teams passcode left on the id,
    `123456789012345?p=TEST…`) is short and control-free, so it passed the #843/#855 length+control
    guards, then string-interpolated into `construct_meeting_url` to build a broken join URL
    (`…/l/meetup-join/…345?p=TEST…` → join_failure) and stored an unfindable `platform_specific_id`.
    It must be refused HERE, typed 422, naming the fix, and write NO row."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", "test-admin-token")
    # The reproduced value from the issue, plus one per URL-structural class + a literal space.
    for bad_id in (
        "123456789012345?p=TESTTEAMSPASSCODE4",  # the reproduced Teams-passcode case
        "abc?def", "abc&def", "abc=def", "abc/def", "abc#def", "abc def",
    ):
        repo = InMemoryMeetingRepo()
        r = _client(repo).post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": bad_id,
        })
        assert r.status_code == 422, f"{bad_id!r} expected typed 422, got {r.status_code} {r.text}"
        detail = r.json()["detail"]
        assert "native_meeting_id" in detail and "passcode" in detail, (
            f"the refusal must name the id and the fix, got: {detail}"
        )
        assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"

    # POSITIVE CONTROL — the id the refusal RECOMMENDS is accepted: a bare id plus a separate
    # passcode is not itself refused by this guard.
    #
    # This control proves acceptance and NOTHING MORE, which is exactly how far it should be read:
    # it asserts an HTTP status, so it cannot see the URL the bot is handed. The refusal above
    # sends callers down this path, so the path's real end — a passcode-bearing Teams URL in the
    # invocation — is proven where it actually lives, one test below.
    repo = InMemoryMeetingRepo()
    ok = _client(repo).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": "123456789012345",
        "passcode": "TESTTEAMSPASSCODE4",
    })
    assert ok.status_code == 201, f"bare id + separate passcode was refused: {ok.text}"


# ── #892: the separate Teams passcode, from the request body to the URL the bot navigates ────────
#
# The seam these tests hold is route → invocation: what `POST /bots` puts in BOT_CONFIG.meetingUrl,
# which is the string `joinMicrosoftTeams` calls `page.goto` with. A 201 says the request was
# accepted; only this says the bot was given an address it can join.

TEAMS_SHORT_ID = "123456789012345"
TEAMS_PASSCODE = "TESTTEAMSPASSCODE4"
TEAMS_THREAD_ID = "19:meeting_AbC-dEf_123@thread.v2"


def _spawned_invocation(runtime) -> dict:
    """The invocation the spawn actually handed the runtime (BOT_CONFIG)."""
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])


@pytest.mark.parametrize("short_id", [TEAMS_SHORT_ID, "1234567890123456"])
def test_teams_short_id_plus_passcode_builds_the_passcode_bearing_join_url(monkeypatch, short_id):
    """#892 A1 — a bare Teams meeting id + its separate `passcode` reaches the bot as the URL
    Teams itself would hand out: `…/meet/<id>?p=<passcode>`.

    PRE-FIX this asserted-nothing path produced `https://teams.microsoft.com/l/meetup-join/
    123456789012345` — wrong on both counts. `/l/meetup-join/` is the THREAD-id deep link, not the
    short id's path, and `construct_meeting_url` took no passcode at all, so there was no seam for
    the credential to arrive through. The old positive control saw none of that because it stopped
    at the 201."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": short_id, "passcode": TEAMS_PASSCODE,
    })
    assert r.status_code == 201, r.text
    inv = _spawned_invocation(runtime)
    assert inv["meetingUrl"] == f"https://teams.microsoft.com/meet/{short_id}?p={TEAMS_PASSCODE}", (
        f"the bot was handed {inv['meetingUrl']!r}"
    )
    # The passcode still rides the invocation's own field too — zoom/jitsi read it from there, and
    # dropping it would trade one silent loss for another.
    assert inv["passcode"] == TEAMS_PASSCODE


@pytest.mark.parametrize("code", ["abc-defg-hij", "ABC-defG-HIJ"])
def test_teams_meet_code_rejected_before_spawn(monkeypatch, code):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    repo = InMemoryMeetingRepo()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": code,
    })
    assert r.status_code == 422, r.text
    assert "google_meet" in r.json()["detail"]
    assert not repo._meetings and not repo.sessions and not runtime.specs


def test_teams_bare_thread_id_is_refused_at_the_door(monkeypatch):
    """A `19:…@thread.v2` id ALONE is not joinable: Teams needs the organizer's tenant from the
    deep link's `context` and otherwise sends the browser to the Microsoft sign-in page (prod,
    7 days to 28 Oct 2026: 9 of 9 bare thread ids ended `teams_auth_redirect`; reproduced on our
    own Graph meeting). PRE-FIX this was a 201 and a bot that could only fail; now it is a 422
    that names the fix, and nothing is spawned or written."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    repo = InMemoryMeetingRepo()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": TEAMS_THREAD_ID,
    })
    assert r.status_code == 422, r.text
    assert "meeting_url" in r.json()["detail"]
    assert runtime.specs == []


def test_teams_thread_id_with_its_link_keeps_the_full_deep_link(monkeypatch):
    """The same thread id WITH the caller's full link joins through that link, `context`
    included — the one address Teams turns into a pre-join for an anonymous guest."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    url = (f"https://teams.microsoft.com/l/meetup-join/{TEAMS_THREAD_ID}/0"
           "?context=%7b%22Tid%22%3a%22t%22%2c%22Oid%22%3a%22o%22%7d")
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": TEAMS_THREAD_ID, "meeting_url": url,
    })
    assert r.status_code == 201, r.text
    assert "context=" in _spawned_invocation(runtime)["meetingUrl"]


def test_teams_17_digit_short_id_joins_at_meet_not_meetup_join(monkeypatch):
    """A 17-digit Teams meeting id is a SHORT id: prod handed such ids out as `/meet/<id>` and
    they joined, while every bare one built onto `/l/meetup-join/` hit the sign-in page."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": "12345678901234567",
    })
    assert r.status_code == 201, r.text
    assert _spawned_invocation(runtime)["meetingUrl"] == "https://teams.microsoft.com/meet/12345678901234567"


def test_teams_passcode_never_reaches_meeting_readback(monkeypatch):
    """#892 A4 — the passcode is on the URL the BOT gets and on nothing that is stored or read
    back. `constructed_meeting_url` is persisted in `meeting.data` and returned on every
    MeetingResponse (and re-sent verbatim by the dashboard's send-bot), so a credential there
    would leak on a path nobody is looking at."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, "passcode": TEAMS_PASSCODE,
    })
    assert r.status_code == 201, r.text
    assert r.json()["constructed_meeting_url"] == f"https://teams.microsoft.com/meet/{TEAMS_SHORT_ID}"
    # …and nowhere in the persisted row either.
    assert TEAMS_PASSCODE not in json.dumps(repo._meetings, default=str)
    # Positive control for the negative: the bot DID get it, so this test cannot pass by the
    # passcode having gone missing everywhere.
    assert TEAMS_PASSCODE in _spawned_invocation(runtime)["meetingUrl"]


def test_teams_base_host_selects_the_web_client_and_rejects_anything_else(monkeypatch):
    """#892 A1 — `teams_base_host` is a DECLARED api.v1 field that the MCP link parser fills for
    every short link it parses (gov/dod clouds, teams.live.com personal meetings). It was read by
    nobody, so a GCC-High caller's bare id was rebuilt on the world-wide host — a different Teams.
    The bot navigates this host, so an unrecognized one is a typed 422, not a passthrough."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    for host in ("gov.teams.microsoft.us", "teams.live.com"):
        runtime = FakeRuntimeClient()
        r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID,
            "passcode": TEAMS_PASSCODE, "teams_base_host": host,
        })
        assert r.status_code == 201, r.text
        assert _spawned_invocation(runtime)["meetingUrl"] == (
            f"https://{host}/meet/{TEAMS_SHORT_ID}?p={TEAMS_PASSCODE}"
        )

    for hostile in ("evil.example.com", "teams.microsoft.com.evil.example.com", "127.0.0.1"):
        repo = InMemoryMeetingRepo()
        r = _client(repo).post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, "teams_base_host": hostile,
        })
        assert r.status_code == 422, f"{hostile!r} expected 422, got {r.status_code} {r.text}"
        assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"


def test_password_aliases_are_422_not_a_silently_dropped_credential(monkeypatch):
    """#892 A2 — the customer's own words: "a validation error instead of silent drop would save a
    lot of debugging". `POST /bots` with `meeting_password` returned 201 and dropped the code, so
    the bot joined nothing and the response said it worked. Refuse before any DB/runtime work and
    name the field that does work."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    for alias in ("password", "meeting_password", "meetingPassword", "pwd", "pass_code"):
        repo = InMemoryMeetingRepo()
        r = _client(repo).post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, alias: TEAMS_PASSCODE,
        })
        assert r.status_code == 422, f"{alias!r} expected 422, got {r.status_code} {r.text}"
        detail = r.json()["detail"]
        assert alias in detail and "passcode" in detail, (
            f"the refusal must name the offending key and the real field, got: {detail}"
        )
        assert repo._meetings == {}, f"refused spawn wrote a meeting row: {repo._meetings}"

    # NEGATIVE CONTROL — the guard fires on a SUPPLIED credential, not on the key's presence. A
    # client that emits `"password": null`/`""` for an unset field asked for nothing; 422-ing it
    # would break working integrations over an absent value.
    for empty in (None, "", "   "):
        r = _client().post("/bots", headers=HEADERS, json={
            "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, "password": empty,
        })
        assert r.status_code == 201, f"empty alias {empty!r} was refused: {r.text}"

    # …and the api.v1 body stays OPEN: an undeclared key that is not a credential still rides
    # through (`continue_meeting` is exactly that, and the dashboard sends it).
    r = _client().post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, "some_future_field": "x",
    })
    assert r.status_code == 201, f"the open request body was narrowed: {r.text}"


def test_full_meeting_url_with_passcode_query_stays_green(monkeypatch):
    """#892 A3 — the path that ALREADY worked keeps working, both ways in: URL-only derivation,
    and a URL with its explicit-ID companion. A caller-supplied URL is authoritative — it passes
    through untouched, and its own `?p=` is never overwritten by a separate `passcode`."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    url = f"https://teams.microsoft.com/meet/{TEAMS_SHORT_ID}?p={TEAMS_PASSCODE}"

    # URL only — platform and id derived, passcode read off the query.
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={"meeting_url": url})
    assert r.status_code == 201, r.text
    inv = _spawned_invocation(runtime)
    assert inv["meetingUrl"] == url and inv["passcode"] == TEAMS_PASSCODE
    assert r.json()["native_meeting_id"] == TEAMS_SHORT_ID

    # URL + its explicit id companion.
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "platform": "teams", "native_meeting_id": TEAMS_SHORT_ID, "meeting_url": url,
    })
    assert r.status_code == 201, r.text
    assert _spawned_invocation(runtime)["meetingUrl"] == url

    # The URL's own passcode WINS over a separate one — the caller pasting a link holds the
    # authoritative credential, and a stale `passcode` field must not rewrite it.
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "meeting_url": url, "passcode": "stale-and-wrong",
    })
    assert r.status_code == 201, r.text
    assert _spawned_invocation(runtime)["meetingUrl"] == url


def test_passcode_is_not_written_onto_non_teams_join_urls(monkeypatch):
    """#892 A- — zoom and jitsi TYPE their passcode into a page (`join/src/zoom/join.ts`,
    `join/src/jitsi/password.ts`) off the invocation's `passcode` field. Appending `?p=` to their
    URLs would corrupt a working join, so the URL rewrite is Teams-short-link-only."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    cases = [
        ("zoom", "9300000013", "https://zoom.us/j/9300000013"),
        ("jitsi", "VexaStandup", "https://meet.jit.si/VexaStandup"),
    ]
    for platform, native_id, url in cases:
        runtime = FakeRuntimeClient()
        r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
            "platform": platform, "native_meeting_id": native_id,
            "meeting_url": url, "passcode": TEAMS_PASSCODE,
        })
        assert r.status_code == 201, r.text
        inv = _spawned_invocation(runtime)
        assert inv["meetingUrl"] == url, f"{platform} URL was rewritten: {inv['meetingUrl']!r}"
        assert inv["passcode"] == TEAMS_PASSCODE

    # Google Meet constructs from the id and takes no passcode in its URL either.
    runtime = FakeRuntimeClient()
    r = _client(InMemoryMeetingRepo(), runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "abc-defg-hij", "passcode": TEAMS_PASSCODE,
    })
    assert r.status_code == 201, r.text
    assert _spawned_invocation(runtime)["meetingUrl"] == "https://meet.google.com/abc-defg-hij"


# ── O-TEL-1: what the spawn resolves when identity answers, and when it does not ─────────────────

async def test_spawn_defaults_capture_signal_on_when_identity_is_unreachable(monkeypatch):
    """No ADMIN_API_URL / a 500 / an admin-api that predates the field → the tape still runs.

    The failure this forbids is silent: a transient identity blip turns fixture collection off
    fleet-wide, prod looks entirely healthy, and nobody notices until someone asks why no fixtures
    arrived. The bot-context lookup is best-effort by contract, so its failure mode must be the
    product default, not the absence of one.
    """
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id="ctx-unreachable", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["captureSignalEnabled"] is True


@pytest.mark.parametrize("ctx,expected,slug", [
    ({"capture_signal": True}, True, "on"),
    ({"capture_signal": False}, False, "off"),
    ({}, True, "absent"),                     # an older admin-api has no such key → default ON
    ({"capture_signal": "false"}, True, "str"),   # only a real boolean false is the kill switch
])
async def test_spawn_threads_capture_signal_from_bot_context(monkeypatch, ctx, expected, slug):
    """One hop, two readers: the same best-effort bot-context call feeds the STT backend AND the
    tape flag. The string case is deliberate — identity normalizes the settings string into a real
    boolean, so a string arriving here means a contract drift, and defaulting ON is the safe read."""
    from vexa_meeting_api.bots.spawn import bot_context

    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)

    async def fake_ctx(_user_id):
        return ctx

    monkeypatch.setattr(bot_context, "fetch_bot_context", fake_ctx)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=USER, platform="google_meet",
                      native_meeting_id=f"ctx-{slug}", redis_url="redis://redis:6379/0",
                      token_secret=SECRET)
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["captureSignalEnabled"] is expected


# ── the workspace a bot belongs to (Vexa-ai/vexa#1648) ───────────────────────────────────────────
# A bot requested from inside a workspace makes the WORKSPACE's meeting: `data.workspace_id` is
# written AT SPAWN, and it is the single fact every member-facing surface reads afterwards. Before
# this, `POST /bots` took no such field and nothing called the after-the-fact bind endpoint, so an
# ad-hoc meeting was owner-only by construction.

def _spawn(client, body, workspaces=None, writable=None):
    headers = dict(HEADERS)
    if workspaces is not None:
        headers["x-user-workspaces"] = ",".join(workspaces)
        headers["x-user-writable-workspaces"] = ",".join(writable if writable is not None else workspaces)
    return client.post("/bots", headers=headers, json=body)


def test_spawn_binds_the_meeting_to_the_callers_workspace(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    repo = InMemoryMeetingRepo()
    r = _spawn(_client(repo), {"platform": "google_meet", "native_meeting_id": "grp-aaaa-bbb",
                               "workspace_id": "team-notes"}, ["team-notes", "other-ws"])
    assert r.status_code == 201, r.text
    assert r.json()["data"]["workspace_id"] == "team-notes"


def test_spawn_without_a_workspace_is_the_meeting_it_has_always_been(monkeypatch):
    """The bind is additive. A caller that names no workspace gets its own private meeting, exactly
    as before — which is what keeps every existing integration behaving as it does today."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(_client(), {"platform": "google_meet", "native_meeting_id": "solo-aaaa-bbb"},
               ["team-notes"])
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


def test_spawn_refuses_a_workspace_the_caller_is_not_in(monkeypatch):
    """THE BODY CANNOT FORGE MEMBERSHIP. `x-user-workspaces` is injected by the gateway from the
    resolved identity; without this check anyone with an api key could publish a meeting into a
    workspace they do not belong to, and every member of it would find a stranger's call in their
    list, on their meeting page and in its live transcript."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(_client(), {"platform": "google_meet", "native_meeting_id": "sneak-aaaa-bbb",
                           "workspace_id": "someone-elses"}, ["team-notes"])
    assert r.status_code == 403
    assert "someone-elses" in r.json()["detail"]

    # and with no membership header at all — the direct/unresolved caller — it is still refused
    assert _spawn(_client(), {"platform": "google_meet", "native_meeting_id": "sneak2-aaaa-bbb",
                              "workspace_id": "team-notes"}).status_code == 403


# ── a worker's bot belongs to where its chat is working (the target rides the identity) ─────────
# An agent worker acting for a person carries its chat's target workspace on the signed identity
# (`x-user-delegation-target`). A bot it sends with no `workspace_id` of its own is that workspace's
# meeting when the person is a member of it — the same default agent-api's page writes apply — and
# `personal` keeps it theirs alone.

def _spawn_as_worker(client, body, workspaces, target):
    # A chat worker: its person is in the loop (`human`), which is the only regime a bot is sent
    # under by a delegated identity (`meeting_api/regime.py`; test_regime.py has the refusals).
    headers = {**HEADERS, "x-user-workspaces": ",".join(workspaces),
               "x-user-writable-workspaces": ",".join(workspaces),
               "x-user-regime": "human", "x-user-delegation-workspaces": "*",
               "x-user-delegation-target": target}
    return client.post("/bots", headers=headers, json=body)


def test_a_workers_bot_belongs_to_the_workspace_its_chat_is_working_in(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(_client(), {"platform": "google_meet", "native_meeting_id": "tgt-aaaa-bbb"},
                         ["team-notes"], "team-notes")
    assert r.status_code == 201, r.text
    assert r.json()["data"]["workspace_id"] == "team-notes"


def test_a_target_that_is_not_a_shared_workspace_of_theirs_binds_nothing(monkeypatch):
    """The target can be the person's own desk, which is not a membership. That is a private
    meeting, exactly as before — never a refusal for a workspace the caller never named."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(_client(), {"platform": "google_meet", "native_meeting_id": "desk-aaaa-bbb"},
                         ["team-notes"], "u_jane")
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


@pytest.mark.parametrize("word", ["personal", "desk"])
def test_personal_keeps_a_workers_bot_private(monkeypatch, word):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn_as_worker(_client(), {"platform": "google_meet", "native_meeting_id": f"{word}-aaaa-bbb",
                                     "workspace_id": word}, ["team-notes"], "team-notes")
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


@pytest.mark.parametrize("bad", ["", "   ", 7, [], {}])
def test_spawn_refuses_a_workspace_id_that_is_not_a_slug(monkeypatch, bad):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(_client(), {"platform": "google_meet", "native_meeting_id": "bad-aaaa-bbb",
                           "workspace_id": bad}, ["team-notes"])
    assert r.status_code == 422, r.text


# ── binding takes write access (vexa_meeting_api.doors.inbound.workspace_write) ───────────────────────────────────

def test_spawn_refuses_to_bind_into_a_workspace_the_caller_only_reads(monkeypatch):
    """A viewer is a member, so the membership check passes — and the bind is still refused: it
    would publish this meeting to every member of a workspace the caller may only read."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    r = _spawn(_client(), {"platform": "google_meet", "native_meeting_id": "view-aaaa-bbb",
                           "workspace_id": "team-notes"}, ["team-notes"], writable=[])
    assert r.status_code == 403 and "edit access" in r.json()["detail"]


def test_a_workers_default_into_a_read_only_workspace_stays_private(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    headers = {**HEADERS, "x-user-workspaces": "team-notes", "x-user-writable-workspaces": "",
               "x-user-regime": "human", "x-user-delegation-workspaces": "*",
               "x-user-delegation-target": "team-notes"}
    r = _client().post("/bots", headers=headers,
                       json={"platform": "google_meet", "native_meeting_id": "ro-aaaa-bbb"})
    assert r.status_code == 201, r.text
    assert "workspace_id" not in (r.json().get("data") or {})


# ── nextcloud_talk: the bot signs in with a deployment account, so its host is allowlisted ──────

_TALK = {"platform": "nextcloud_talk", "native_meeting_id": "abc123xy",
         "meeting_url": "https://cloud.example.org/call/abc123xy", "bot_name": "Note Taker"}


def test_post_bots_nextcloud_talk_201_on_declared_host(monkeypatch):
    _spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post("/bots", headers=HEADERS, json=_TALK)
    assert r.status_code == 201, r.text
    assert r.json()["platform"] == "nextcloud_talk"
    assert r.json()["native_meeting_id"] == "abc123xy"
    inv = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
    assert inv["platform"] == "nextcloud_talk"
    assert inv["meetingUrl"] == "https://cloud.example.org/call/abc123xy"
    # The login is not in the spec; the runtime's Talk profile adds it.
    assert runtime.specs[0]["profile"] == "nextcloud-talk-bot"
    assert not any(k.startswith("NEXTCLOUD_") for k in runtime.specs[0]["env"])


@pytest.mark.parametrize("hosts, url", [
    ("cloud.example.org", "https://evil.example.net/call/abc123xy"),
    ("cloud.example.org", "http://cloud.example.org/call/abc123xy"),
    (None, _TALK["meeting_url"]),
    ("cloud.example.org", "https://evil.example\\@cloud.example.org/call/abc123xy"),
    ("cloud.example.org", "https://user:pw@cloud.example.org/call/abc123xy"),
    ("cloud.example.org", "https://cloud.example.org:8443/call/abc123xy"),
])
def test_post_bots_nextcloud_talk_undeclared_host_422(monkeypatch, hosts, url):
    """The login must never travel to a host the operator did not name, nor in cleartext."""
    _spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    if hosts:
        monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", hosts)
    else:
        monkeypatch.delenv("VEXA_NEXTCLOUD_HOSTS", raising=False)
    repo = InMemoryMeetingRepo()
    r = _client(repo).post("/bots", headers=HEADERS, json={**_TALK, "meeting_url": url})
    assert r.status_code == 422, r.text
    assert repo._meetings == {}


def test_post_bots_nextcloud_talk_declared_port_201(monkeypatch):
    _spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org:8443")
    r = _client().post("/bots", headers=HEADERS,
                       json={**_TALK, "meeting_url": "https://cloud.example.org:8443/call/abc123xy"})
    assert r.status_code == 201, r.text


def test_post_bots_nextcloud_talk_token_mismatch_422(monkeypatch):
    _spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    r = _client().post("/bots", headers=HEADERS, json={**_TALK, "native_meeting_id": "other999"})
    assert r.status_code == 422, r.text


def test_post_bots_nextcloud_talk_url_only_derives_token(monkeypatch):
    _spawn_env(monkeypatch)
    monkeypatch.setenv("NEXTCLOUD_TALK_USERS", "*")
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    r = _client().post("/bots", headers=HEADERS,
                       json={"meeting_url": "https://cloud.example.org/call/abc123xy"})
    assert r.status_code == 201, r.text
    assert (r.json()["platform"], r.json()["native_meeting_id"]) == ("nextcloud_talk", "abc123xy")


@pytest.mark.parametrize("users, status", [(None, 422), (f"{USER}0", 403), (str(USER), 201)])
def test_post_bots_nextcloud_talk_is_for_the_people_the_operator_names(monkeypatch, users, status):
    """The one Nextcloud login can enter every room its user is in."""
    _spawn_env(monkeypatch)
    monkeypatch.setenv("VEXA_NEXTCLOUD_HOSTS", "cloud.example.org")
    monkeypatch.delenv("NEXTCLOUD_TALK_USERS", raising=False)
    if users:
        monkeypatch.setenv("NEXTCLOUD_TALK_USERS", users)
    runtime = FakeRuntimeClient()
    r = _client(runtime=runtime).post("/bots", headers=HEADERS, json=_TALK)
    assert r.status_code == status, r.text
    assert len(runtime.specs) == (status == 201)


# ── #1866 C2: a spawn can arm the bot's voice ───────────────────────────────────────────────────


def _spawn_voice(monkeypatch, extra: dict):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = _client(repo, runtime).post(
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
