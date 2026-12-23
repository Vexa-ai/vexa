"""``POST /bots``: what the body asks reaches the bot, and each outcome is its HTTP status."""
from __future__ import annotations

import json

import pytest

from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.bots_client import bots_client, HEADERS, SECRET


def test_post_bots_201(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    client = bots_client()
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
    r = bots_client(runtime=runtime).post("/bots", headers={"x-user-id": "77"},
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
    r = bots_client(runtime=runtime).post("/bots", headers=HEADERS,
                                      json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij", **body})
    # Refused outright or spawned as an ordinary bot: never a test-room spec.
    assert all("resourceClass" not in spec for spec in runtime.specs), runtime.specs
    assert r.status_code in (201, 400, 422), r.text


@pytest.mark.parametrize("extra", HEADER_TRIES)
def test_a_customer_cannot_pick_the_test_room_class_from_a_header(monkeypatch, extra):
    _test_room_env(monkeypatch)
    runtime = FakeRuntimeClient()
    r = bots_client(runtime=runtime).post("/bots", headers={**HEADERS, **extra},
                                      json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 201, r.text
    assert "resourceClass" not in runtime.specs[0]


def test_post_bots_forwards_automatic_leave_to_invocation(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = bots_client(repo, runtime).post(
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
    r = bots_client(runtime=runtime).post(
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
    r = bots_client().post("/bots", headers=HEADERS,
                       json={"platform": "google_meet", "native_meeting_id": "long-meeting",
                             "automatic_leave": {"max_bot_time": asked}})
    assert r.status_code == 422 and "max_bot_time" in r.text


def test_post_bots_legacy_everyone_left_alias_still_works(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    runtime = FakeRuntimeClient()
    r = bots_client(runtime=runtime).post(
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
    r = bots_client(runtime=runtime).post(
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
    r = bots_client(runtime=runtime).post(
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
    r = bots_client(runtime=runtime).post(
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
    r = bots_client(runtime=runtime).post(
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
    r = bots_client().post(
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
    client = bots_client(repo, runtime)
    body = {"platform": "google_meet", "native_meeting_id": "dup"}
    assert client.post("/bots", headers=HEADERS, json=body).status_code == 201
    assert client.post("/bots", headers=HEADERS, json=body).status_code == 409


def test_post_bots_429_on_quota(monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    client = bots_client(runtime=FakeRuntimeClient(quota_exceeded=True))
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
    client = bots_client(repo, runtime)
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
    client = bots_client()
    r = client.post("/bots", json={"platform": "google_meet", "native_meeting_id": "x"})
    assert r.status_code == 401


def test_post_bots_transcribe_without_stt_fails_loud(monkeypatch):
    """No env TRANSCRIPTION_SERVICE_URL and no Settings backend → 503 when transcribe_enabled."""
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_URL", raising=False)
    monkeypatch.delenv("TRANSCRIPTION_SERVICE_TOKEN", raising=False)
    client = bots_client()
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
    client = bots_client(repo, runtime)
    r = client.post("/bots", headers=HEADERS,
                    json={"platform": "google_meet", "native_meeting_id": "settings-stt"})
    assert r.status_code == 201, r.text
    inv = json.loads(runtime.specs[0]["env"]["BOT_CONFIG"])
    assert inv["transcriptionServiceUrl"] == "https://stt-settings.example.com"
    row = next(iter(repo._meetings.values()))
    assert row["data"]["transcription_provider"] == "customer"
