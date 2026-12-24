"""``automatic_leave.max_bot_time`` shortens a bot's time in the meeting and never lengthens it: the
deployment's ``BOT_MAX_ACTIVE_MS`` (4 h by default) is the limit, however the bot is started."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.spawn import admission_queue, request_bot
from vexa_meeting_api.bots.spawn.auto_join.sweep import auto_join_tick
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import MAX_BOT_TIME_CEILING_MS, deployment_max_active_ms
from vexa_meeting_api.bots.spawn.request_options import resolve_automatic_leave
from vexa_meeting_api.bots.spawn.respawn_sweep import respawn_due
from vexa_meeting_api.bots.spawn.tests import test_admission_queue as queue
from vexa_meeting_api.bots.spawn.tests.bots_client import HEADERS, SECRET, USER, bots_client, spawn_env, spawned_invocation

HOUR = 3_600_000
WIRING = {"redis_url": "r", "token_secret": SECRET}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    spawn_env(monkeypatch)
    monkeypatch.delenv("BOT_MAX_ACTIVE_MS", raising=False)


def _given(runtime, i=-1):
    """What the bot is told; None is the deployment's own value, which the runtime gives every bot."""
    return runtime.specs[i]["env"].get("BOT_MAX_ACTIVE_MS")


@pytest.mark.parametrize("deployment, asked, applies", [
    (None, HOUR, HOUR),
    (None, 6 * HOUR, 4 * HOUR),
    (None, 2**40, 4 * HOUR),
    (None, None, None),
    ("", 6 * HOUR, 4 * HOUR),
    (str(2 * HOUR), 3 * HOUR, 2 * HOUR),
    (str(2 * HOUR), HOUR, HOUR),
    (str(12 * HOUR), 6 * HOUR, 6 * HOUR),
    (str(12 * HOUR), 24 * HOUR, 12 * HOUR),
    (str(12 * HOUR), None, None),
    (str(2**40), 2**40, MAX_BOT_TIME_CEILING_MS),
])
def test_the_smaller_of_the_two_applies_and_is_told_back(monkeypatch, deployment, asked, applies):
    if deployment is not None:
        monkeypatch.setenv("BOT_MAX_ACTIVE_MS", deployment)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    r = bots_client(repo, runtime).post("/bots", headers=HEADERS, json={
        "platform": "google_meet", "native_meeting_id": "long-meeting",
        "automatic_leave": {"max_bot_time": asked, "max_wait_for_admission": 321_000}})
    assert r.status_code == 201, r.text
    assert _given(runtime) == (None if applies is None else str(applies))
    assert r.json()["data"].get("max_bot_time") == applies
    assert spawned_invocation(runtime)["automaticLeave"] == {"waitingRoomTimeout": 321_000}


@pytest.mark.parametrize("raw, read", [("7200000", 7_200_000), (" 7.2e6 ", 7_200_000), ("0", 4 * HOUR), ("-1", 4 * HOUR),
                                       ("four", 4 * HOUR), ("inf", 4 * HOUR), ("nan", 4 * HOUR), ("7_200_000", 4 * HOUR)])
def test_the_deployments_value_is_read_as_the_bot_reads_it(monkeypatch, raw, read):
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", raw)
    assert deployment_max_active_ms() == read


async def test_a_queued_start_is_held_to_the_limit_of_the_moment_it_starts(monkeypatch):
    async def no_peak(repo, user_id, days):
        return None
    monkeypatch.setattr(queue.admission, "account_peak", no_peak)
    queue._context(monkeypatch, queue._ctx(**queue.ON))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    first = await queue._spawn(repo, runtime, queue.A, "m-1")
    waiting = await queue._spawn(repo, runtime, queue.A, "m-2",
                                 automatic_leave=resolve_automatic_leave({"max_bot_time": 9 * HOUR}))
    assert (waiting["status"], waiting["data"]["max_bot_time"]) == ("queued", 4 * HOUR)
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(2 * HOUR))
    repo.set_status(first["id"], "completed")
    assert (await admission_queue.admit_tick(repo, await queue._admit(repo, runtime)))["admitted"] == 1
    assert _given(runtime) == str(2 * HOUR)
    assert repo._meetings[waiting["id"]]["data"]["max_bot_time"] == 2 * HOUR


async def test_a_calendars_bot_has_the_deployments_value():
    now = datetime(2026, 8, 17, 15, 0, tzinfo=timezone.utc)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    repo._meetings[1] = {
        "id": 1, "user_id": USER, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
        "platform_specific_id": "abc-defg-hij", "status": "scheduled", "bot_container_id": None,
        "start_time": None, "end_time": None, "created_at": "2026-08-17T09:00:00Z", "updated_at": "2026-08-17T09:00:00Z",
        "data": {"title": "t", "auto_join": True, "scheduled_at": now.isoformat()}}
    assert (await auto_join_tick(repo, runtime, now=now, allow_uncapped=True, **WIRING))["spawned"] == 1
    assert _given(runtime) is None
    assert "max_bot_time" not in repo._meetings[1]["data"]


async def test_the_next_pod_of_a_google_meet_bot_is_held_to_it_too(monkeypatch):
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    meeting = await request_bot(repo, runtime, user_id=USER, platform="google_meet", native_meeting_id="abc-defg-hij",
                                automatic_leave=resolve_automatic_leave({"max_bot_time": 9 * HOUR}), **WIRING)
    assert _given(runtime) == str(4 * HOUR)
    data = repo._meetings[meeting["id"]]["data"]
    data[meet_respawn.KEY] = {**data[meet_respawn.KEY], "state": meet_respawn.PENDING, "next_at": "2026-01-01T00:00:00Z",
                              "attempts": [{"refused": True}]}
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(2 * HOUR))
    await respawn_due(repo, runtime, now=datetime.now(timezone.utc) + timedelta(seconds=120), **WIRING)
    assert len(runtime.specs) == 2 and _given(runtime) == str(2 * HOUR)
    assert repo._meetings[meeting["id"]]["data"]["max_bot_time"] == 2 * HOUR


async def test_a_meeting_continued_without_a_limit_drops_the_earlier_one():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    ask = {"user_id": USER, "platform": "google_meet", "native_meeting_id": "abc-defg-hij", **WIRING}
    first = await request_bot(repo, runtime, automatic_leave=resolve_automatic_leave({"max_bot_time": HOUR}), **ask)
    repo.set_status(first["id"], "completed")
    again = await request_bot(repo, runtime, continue_meeting=True, **ask)
    assert again["id"] == first["id"] and _given(runtime) is None
    assert again["data"].get("max_bot_time") is None
