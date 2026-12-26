"""What meeting-api does with identity's internal answers, fed the identity.v1 goldens over HTTP.

Identity's own test holds its routes to the same goldens, so a field renamed on either side fails one of the
two. The answers go through the real readers and are judged by what they decide: the cap, the block list, the
speech service, the role. The expected values are read from the golden, never written here.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from vexa_meeting_api.bots.bot_accounts.admin_http import HttpAdminOracle
from vexa_meeting_api.bots.lifecycle.meet_respawn import POLICY_KEY
from vexa_meeting_api.bots.spawn import admission, admission_queue, bot_context, request_bot
from vexa_meeting_api.bots.spawn.admission_recheck import IdentityApiKeys
from vexa_meeting_api.bots.spawn.auto_join import sweep
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.doors.outbound.workspace_roles import IdentityWorkspaceRoles
from vexa_meeting_api.meeting.sharing import reader_directory
from vexa_meeting_api.schedule.calendar_sync import fetch_configs
from vexa_meeting_api.schedule.calendar_sync.connections import CONFIGS_PAGE_USERS, active_configs

ADMIN, INTERNAL, SECRET = "http://admin-api:8001", "internal-secret-for-tests", "meeting-token-secret-for-tests"
PERSON, KEY = 41, 5
NOW = datetime(2026, 7, 10, 15, 0, 0, tzinfo=timezone.utc)
GOLDEN = next(p for p in Path(__file__).resolve().parents
              if (p / "meetings" / "meeting-api").is_dir()) / "meetings/shared/contracts/identity.v1/golden"


def _golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


@pytest.fixture
def identity(monkeypatch):
    """Identity answers the given goldens on the contract's paths and 404 on any other."""
    monkeypatch.setenv("ADMIN_API_URL", ADMIN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL)
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.deployment.example")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "deployment-token")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "true")
    monkeypatch.delenv("VEXA_BOT_LIMITS_REQUIRED", raising=False)
    real, paths = httpx.AsyncClient, _golden("InternalPaths.all")

    def answers(*goldens):
        queues: dict = {}
        for name in goldens:
            path = paths[name.split(".")[0]].format(user_id=PERSON, key_id=KEY)
            queues.setdefault(path, []).append(_golden(name))

        def handler(request):
            assert request.headers["X-Internal-Secret"] == INTERNAL
            queue = queues.get(request.url.path)
            if not queue:
                return httpx.Response(404, json={"detail": "Not Found"})
            return httpx.Response(200, json=queue.pop(0) if len(queue) > 1 else queue[0])

        monkeypatch.setattr(httpx, "AsyncClient",
                            lambda *a, **kw: real(*a, **{**kw, "transport": httpx.MockTransport(handler)}))
    return answers


async def _started(**asked) -> tuple[dict, dict]:
    """The invocation and the meeting row of one start by the person."""
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    await request_bot(repo, runtime, user_id=PERSON, platform="google_meet", native_meeting_id="abc-defg-hij",
                      redis_url="redis://redis:6379/0", token_secret=SECRET, **asked)
    return json.loads(runtime.specs[0]["env"]["BOT_CONFIG"]), next(iter(repo._meetings.values()))


async def test_a_start_runs_with_the_persons_settings(identity):
    golden = _golden("BotContext.full")
    identity("BotContext.full")
    invocation, row = await _started()
    assert invocation["botName"] == golden["bot_name"]
    assert invocation["captureSignalEnabled"] is golden["capture_signal"]
    assert invocation["allowedLanguages"] == golden["transcription_language"]["allowed_languages"]
    speech = golden["transcription"]
    assert (invocation["transcriptionServiceUrl"], invocation["transcriptionServiceToken"],
            invocation["transcriptionModel"], invocation["transcriptionServiceOwner"]) == (
        speech["url"], speech["token"], speech["model"], speech["provider"])
    assert row["data"]["meet_respawn"]["rule"] == golden[POLICY_KEY]


async def test_the_live_sound_goes_to_the_persons_receiver_only_when_asked(identity, monkeypatch):
    monkeypatch.setenv("VEXA_PARTICIPANT_AUDIO", "true")
    identity("BotContext.full")
    invocation, _ = await _started()
    assert "participantAudio" not in invocation
    invocation, _ = await _started(participant_audio=True, chat_stop_words=["stop recording"],
                                   chat_notice="Write stop recording to end it.")
    assert invocation["participantAudio"] == _golden("BotContext.full")["participant_audio"]


async def test_the_bot_limits_decide_the_cap_and_the_queue(identity, monkeypatch):
    golden = _golden("BotContext.full")
    settings, own_cap = golden["bot_limits"]["admission"], golden["max_concurrent"]
    identity("BotContext.full")
    context = await bot_context.fetch_bot_context(PERSON)
    asked = []

    async def peak(_repo, _user_id, days):
        asked.append(days)
        return 10

    monkeypatch.setattr(admission, "account_peak", peak)
    grown = await admission.admit(context, own_cap, user_id=PERSON)
    assert (grown.mode, grown.cap) == (settings["mode"], int(settings["peak_factor"] * 10))
    assert asked == [settings["peak_window_days"]]
    assert admission.ceiling(own_cap, settings, None) == settings["floor"]
    assert admission_queue.enabled(context) and admission_queue.account_cap(context) == own_cap


def _planned(organiser):
    event = {"component": {"properties": {"ORGANIZER": [{"value": f"mailto:{organiser}"}]}}}
    repo = InMemoryMeetingRepo()
    repo._meetings[1] = {
        "id": 1, "user_id": PERSON, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
        "platform_specific_id": "abc-defg-hij", "status": "scheduled", "bot_container_id": None,
        "start_time": None, "end_time": None, "created_at": "2026-07-08T09:00:00Z",
        "updated_at": "2026-07-08T09:00:00Z",
        "data": {"title": "t", "auto_join": True, "scheduled_at": (NOW + timedelta(seconds=30)).isoformat(),
                 "calendar_sources": [{"id": "c1", "uid": "u1", "auto_join": True, "event": event}]}}
    return repo


async def _tick(repo, monkeypatch):
    """One pass of the calendar sweep: its counters, and what each start was asked with."""
    starts = []

    async def start(_repo, _runtime, **asked):
        starts.append(asked)
        return {}

    monkeypatch.setattr(sweep, "request_bot", start)
    counters = await sweep.auto_join_tick(
        repo, FakeRuntimeClient(), now=NOW, token_secret=SECRET, redis_url="redis://r",
        fetch_bot_context=bot_context.bot_context_fetcher(ADMIN, INTERNAL))
    return counters, starts


async def test_the_calendar_bot_starts_under_the_persons_cap_and_webhook(identity, monkeypatch):
    golden = _golden("BotContext.full")
    identity("BotContext.full")
    _, (asked,) = await _tick(_planned("host@partner.example"), monkeypatch)
    for field in ("max_concurrent", "bot_name", "webhook_url", "webhook_secret", "webhook_events"):
        assert asked[field] == golden[field], field


async def test_the_calendar_bot_stays_out_of_a_blocked_meeting(identity, monkeypatch):
    identity("BotContext.full")
    for entry in _golden("BotContext.full")["auto_join_block"]:
        counters, starts = await _tick(_planned(entry if "@" in entry else f"host@{entry}"), monkeypatch)
        assert starts == [] and counters["blocked"] == 1, entry


async def test_the_sync_reads_every_page_of_the_connected_calendars(identity):
    first, last = _golden("CalendarConfigs.first-page"), _golden("CalendarConfigs.last-page")
    identity("CalendarConfigs.first-page", "CalendarConfigs.last-page")
    configs = await fetch_configs(ADMIN, INTERNAL)
    assert configs == first["configs"] + last["configs"]
    assert CONFIGS_PAGE_USERS <= 500     # the largest page identity gives
    kept = [c["calendar_id"] for c in active_configs(configs, PERSON)]
    assert kept == [c["calendar_id"] for c in first["configs"] if not c.get("deleted")]


async def test_a_reader_is_named_by_their_address(identity):
    identity("PersonEmail.person")
    assert await reader_directory.from_env()(PERSON) == _golden("PersonEmail.person")["email"]


async def test_the_role_in_each_workspace(identity):
    rows = _golden("PersonMemberships.roles")["memberships"]
    identity("PersonMemberships.roles")
    roles = IdentityWorkspaceRoles(ADMIN, INTERNAL)
    assert [await roles.role_of(PERSON, row["workspace_id"]) for row in rows] == [row["role"] for row in rows]
    assert await roles.role_of(PERSON, "ws_other") is None
    assert await reader_directory.writable_from_env()(PERSON) == {
        row["workspace_id"] for row in rows if row["role"] in ("owner", "contributor")}


async def test_who_is_an_administrator(identity):
    golden = _golden("PersonAdmin.admin")
    identity("PersonAdmin.admin")
    assert await HttpAdminOracle(ADMIN, INTERNAL).roles(PERSON) == {
        "is_admin": golden["is_admin"], "admin_account": golden["admin_account"]}


@pytest.mark.parametrize("name", ["PersonApiKey.live", "PersonApiKey.ended"])
async def test_whether_a_key_is_live(identity, name):
    identity(name)
    assert await IdentityApiKeys(ADMIN, INTERNAL).is_active(PERSON, KEY) is _golden(name)["active"]
