"""The longest time in the meeting as a hot value (``capture.maxActiveMs``): a caller's ``max_bot_time`` can only
shorten it, and the credentials a bot holds outlive the longest it can run."""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from doubles.places import MEETINGS
from vexa_meeting_api.bots.hot import ENV_VAR, deployment
from vexa_meeting_api.bots.hot.bounds import SETTING_BOUNDS, normalize
from vexa_meeting_api.bots.hot.fakes import FakeHotSource
from vexa_meeting_api.bots.hot.hot_bots import HotBots
from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.spawn import admission_queue, request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.invocation import DEFAULT_MAX_ACTIVE_MS, PROCESS_DEADLINE_MARGIN_MS
from vexa_meeting_api.bots.spawn.request_options import resolve_automatic_leave
from vexa_meeting_api.bots.spawn.respawn_sweep import respawn_due
from vexa_meeting_api.bots.spawn.tests import test_admission_queue as queue
from vexa_meeting_api.bots.spawn.tests.bots_client import SECRET, USER, spawn_env
from vexa_meeting_api.bots.spawn.tests.test_workload_redis import FakeAsyncRedis
from vexa_meeting_api.bots.spawn.workload_redis import BOT_REDIS_USER_SLACK_S, BotRedisUsers
from vexa_meeting_api.doors.inbound import meeting_token

HOUR = 3_600_000
KEY = Ed25519PrivateKey.generate()
WIRING = {"redis_url": "r", "token_secret": SECRET}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    spawn_env(monkeypatch)
    for name in ("BOT_MAX_ACTIVE_MS", "MEETING_TOKEN_TTL_SECONDS", "VEXA_LOBBY_BUDGET_S"):
        monkeypatch.delenv(name, raising=False)


def _rollout(monkeypatch, *, rev=1, join_policy=None, **settings):
    """A signed rollout in force whose default has ``settings`` and ``join_policy``."""
    payload = json.dumps({
        "schema": "bot-hot-rollout.v1", "rev": rev, "off": False, "artifacts": {}, "variants": [], "test_rooms": [],
        "default": {"join": "image", "capture": "image", **({"settings": settings} if settings else {}),
                    **({"join_policy": join_policy} if join_policy else {})}})
    signature = base64.b64encode(KEY.sign(b"bot-hot-rollout.v1\n" + payload.encode())).decode()
    body = json.dumps({"payload": payload, "key_id": "k", "signature": signature}).encode()
    monkeypatch.setattr(deployment, "_default",
                        HotBots(keys={"k": KEY.public_key()}, source=FakeHotSource({"rollout.json": body})))


async def _start(leave=None, *, platform="google_meet", native="abc-defg-hij", repo=None, **more):
    """(what the bot is given, its meeting) of one start."""
    runtime = FakeRuntimeClient()
    meeting = await request_bot(repo or InMemoryMeetingRepo(), runtime, user_id=USER, platform=platform,
                                native_meeting_id=native, automatic_leave=resolve_automatic_leave(leave),
                                **{**WIRING, **more})
    return runtime.specs[0]["env"], meeting


def _cap(env):
    """The longest time the bot takes: the launch document over its variable (hot/env.ts), else 4 hours."""
    hot = json.loads(env.get(ENV_VAR, "{}")).get("settings", {}).get("capture", {}).get("maxActiveMs")
    return hot or int(env.get("BOT_MAX_ACTIVE_MS") or DEFAULT_MAX_ACTIVE_MS)


def _token_seconds(env):
    claims = meeting_token.verify_meeting_token(json.loads(env["VEXA_BOT_CONFIG"])["token"], secret=SECRET)
    return claims["exp"] - claims["iat"]


def test_the_row_of_the_table():
    row = SETTING_BOUNDS["capture"]["maxActiveMs"]
    assert row == {"env": "BOT_MAX_ACTIVE_MS", "type": "int", "default": 4 * HOUR, "min": HOUR, "max": 8 * HOUR}
    for bad in (HOUR - 1, 8 * HOUR + 1, 0, -1, 5.5 * HOUR, "14400000", None, True):
        kept, problems = normalize({"capture": {"maxActiveMs": bad}}, SETTING_BOUNDS, "settings")
        assert kept == {} and len(problems) == 1, bad


def test_the_bot_s_own_numbers_are_the_ones_used_here():
    code = (MEETINGS / "bot/src/orchestrator/active-cap.ts").read_text()
    number = {name: eval(product) for name, product in re.findall(r"export const (\w+) = ([\d *]+);", code)}  # noqa: S307
    assert number == {"DEFAULT_MAX_ACTIVE_MS": DEFAULT_MAX_ACTIVE_MS,
                      "PROCESS_DEADLINE_MARGIN_MS": PROCESS_DEADLINE_MARGIN_MS}


@pytest.mark.parametrize("rollout", [None, {}, {"capture": {"csrcDeathMs": 30000}}])
async def test_without_the_value_nothing_changes(monkeypatch, rollout):
    if rollout is not None:
        _rollout(monkeypatch, **rollout)
    env, meeting = await _start()
    assert "BOT_MAX_ACTIVE_MS" not in env and _cap(env) == 4 * HOUR
    assert _token_seconds(env) == 18000 and "max_bot_time" not in meeting["data"]
    env, meeting = await _start({"max_bot_time": 4 * HOUR})
    assert _cap(env) == meeting["data"]["max_bot_time"] == 4 * HOUR and _token_seconds(env) == 18000


@pytest.mark.parametrize("deployment_ms, hot, asked, runs", [
    (None, 8 * HOUR, None, 8 * HOUR),
    (None, 8 * HOUR, 600_000, 600_000),            # the caller's is shorter, also under the table's own minimum
    (None, 8 * HOUR, 2 * HOUR, 2 * HOUR),
    (None, 6 * HOUR, 5 * HOUR, 5 * HOUR),          # past the deployment's 4 h, inside the hot value
    (None, 6 * HOUR, 6 * HOUR, 6 * HOUR),
    (None, 2 * HOUR, None, 2 * HOUR),
    (12 * HOUR, None, 10 * HOUR, 10 * HOUR),       # no hot value: the operator's own, past the table's bounds
])
async def test_the_smaller_of_the_caller_s_and_the_hot_one_applies(monkeypatch, deployment_ms, hot, asked, runs):
    if deployment_ms:
        monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(deployment_ms))
    _rollout(monkeypatch, names={"claimMinShare": 0.7}, **({"capture": {"maxActiveMs": hot}} if hot else {}))
    env, meeting = await _start({"max_bot_time": asked} if asked else None)
    assert _cap(env) == runs
    assert meeting["data"].get("max_bot_time") == (runs if asked else None)
    assert json.loads(env[ENV_VAR])["settings"]["names"] == {"claimMinShare": 0.7}      # the rest still arrives


@pytest.mark.parametrize("deployment_ms, hot, asked", [
    (None, 6 * HOUR, 9 * HOUR),
    (None, 2 * HOUR, 3 * HOUR),                    # inside the deployment's 4 h, past the hot value
    (12 * HOUR, 6 * HOUR, 10 * HOUR),
])
async def test_a_caller_s_time_over_the_hot_value_is_held_to_it(monkeypatch, deployment_ms, hot, asked):
    if deployment_ms:
        monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(deployment_ms))
    _rollout(monkeypatch, capture={"maxActiveMs": hot})
    env, meeting = await _start({"max_bot_time": asked, "max_time_left_alone": asked})
    assert _cap(env) == meeting["data"]["max_bot_time"] == hot
    assert meeting["data"]["leave_times_held"] == {"max_bot_time": hot, "max_time_left_alone": hot}


async def _no_peak(repo, user_id, days):
    return None


async def test_a_queued_start_takes_the_hot_value_of_the_moment_it_starts(monkeypatch):
    monkeypatch.setattr(queue.admission, "account_peak", _no_peak)
    queue._context(monkeypatch, queue._ctx(**queue.ON))
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    first = await queue._spawn(repo, runtime, queue.A, "m-1")
    waiting = await queue._spawn(repo, runtime, queue.A, "m-2",
                                 automatic_leave=resolve_automatic_leave({"max_bot_time": 7 * HOUR}))
    assert (waiting["status"], waiting["data"]["max_bot_time"]) == ("queued", 7 * HOUR)
    _rollout(monkeypatch, rev=2, capture={"maxActiveMs": 6 * HOUR})
    repo.set_status(first["id"], "completed")
    assert (await admission_queue.admit_tick(repo, await queue._admit(repo, runtime)))["admitted"] == 1
    assert _cap(runtime.specs[-1]["env"]) == 6 * HOUR
    assert repo._meetings[waiting["id"]]["data"]["max_bot_time"] == 6 * HOUR


async def test_the_next_pod_of_a_google_meet_bot_takes_the_hot_value_of_its_moment(monkeypatch):
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _, meeting = await _start({"max_bot_time": 7 * HOUR}, repo=repo)
    data = repo._meetings[meeting["id"]]["data"]
    data[meet_respawn.KEY] = {**data[meet_respawn.KEY], "state": meet_respawn.PENDING, "next_at": "2026-01-01T00:00:00Z",
                              "attempts": [{"refused": True}]}
    _rollout(monkeypatch, rev=2, capture={"maxActiveMs": 6 * HOUR})
    await respawn_due(repo, runtime, now=datetime.now(timezone.utc) + timedelta(seconds=120), **WIRING)
    assert _cap(runtime.specs[0]["env"]) == repo._meetings[meeting["id"]]["data"]["max_bot_time"] == 6 * HOUR


async def test_a_continued_meeting_takes_the_hot_value_of_its_moment(monkeypatch):
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    repo = InMemoryMeetingRepo()
    env, first = await _start(repo=repo)
    assert _cap(env) == 8 * HOUR
    repo.set_status(first["id"], "completed")
    _rollout(monkeypatch, rev=2, capture={"maxActiveMs": 6 * HOUR})
    env, again = await _start(repo=repo, continue_meeting=True)
    assert again["id"] == first["id"] and _cap(env) == 6 * HOUR


async def test_a_call_a_voice_note_and_discord_keep_their_own_limits(monkeypatch):
    monkeypatch.setenv("DISCORD_USERS", "*")
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    env, _ = await _start(platform="discord", native="123456789012345678")
    assert ENV_VAR not in env and "BOT_MAX_ACTIVE_MS" not in env and _token_seconds(env) == 18000
    env, _ = await _start(platform="voice_note", native="note-1")
    assert "BOT_MAX_ACTIVE_MS" not in env and _token_seconds(env) == 18000


@pytest.mark.parametrize("leave, configured, at_least_ms", [
    (None, None, 900_000 + 8 * HOUR),
    ({"max_wait_for_admission": 2 * HOUR}, None, 10 * HOUR),
    ({"max_time_left_alone": 8 * HOUR}, None, 900_000 + 8 * HOUR + 60_000),       # the bot raises its cap to this
])
async def test_the_token_outlives_the_longest_a_bot_can_run(monkeypatch, leave, configured, at_least_ms):
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    env, _ = await _start(leave)
    assert _token_seconds(env) * 1000 > at_least_ms + PROCESS_DEADLINE_MARGIN_MS


@pytest.mark.parametrize("leave, longest_ms", [(None, 12 * HOUR), ({"max_bot_time": 6 * HOUR}, 6 * HOUR)])
async def test_the_token_outlives_the_deployment_s_own_longest_time(monkeypatch, leave, longest_ms):
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(12 * HOUR))
    env, _ = await _start(leave)
    assert _token_seconds(env) * 1000 >= 900_000 + longest_ms + PROCESS_DEADLINE_MARGIN_MS


async def test_a_bot_with_the_deployment_s_longer_time_keeps_its_redis_user(monkeypatch):
    monkeypatch.setenv("BOT_MAX_ACTIVE_MS", str(12 * HOUR))
    clock, redis, repo = _Clock(monkeypatch), FakeAsyncRedis(), InMemoryMeetingRepo()
    users = _redis_users(redis, clock, 18000)
    env, _ = await _start(native="long-meet-one", repo=repo, redis_grant=users.grant)
    user = urlsplit(json.loads(env["VEXA_BOT_CONFIG"])["redisUrl"]).username
    clock.now += timedelta(milliseconds=900_000 + 12 * HOUR + PROCESS_DEADLINE_MARGIN_MS)
    await _start(native="later-meet-one", repo=repo, redis_grant=users.grant)
    assert user in redis.users


@pytest.mark.parametrize("wait_ms", [None, 0, HOUR])
async def test_the_token_outlives_the_wait_for_a_zoom_host(monkeypatch, wait_ms):
    """A host who starts at the last moment, a waiting room to its end, and the longest time in the meeting."""
    policy = None if wait_ms is None else {"zoom": {"hostNotStartedMaxWaitMs": wait_ms}}
    _rollout(monkeypatch, join_policy=policy, capture={"maxActiveMs": 8 * HOUR})
    leave = {"max_wait_for_admission": HOUR}
    env, _ = await _start(leave, platform="zoom", native="89012345678")
    waited = 600_000 if wait_ms is None else wait_ms
    assert _token_seconds(env) * 1000 == 900_000 + waited + HOUR + 8 * HOUR + PROCESS_DEADLINE_MARGIN_MS
    env, _ = await _start(leave)
    assert _token_seconds(env) * 1000 == 900_000 + HOUR + 8 * HOUR + PROCESS_DEADLINE_MARGIN_MS


async def test_the_token_is_never_shorter_than_the_deployment_s(monkeypatch):
    _rollout(monkeypatch, capture={"maxActiveMs": HOUR})
    assert _token_seconds((await _start())[0]) == 18000
    monkeypatch.setenv("MEETING_TOKEN_TTL_SECONDS", "86400")
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    assert _token_seconds((await _start())[0]) == 86400


class _Clock:
    """One time for the tokens and the Redis users."""

    def __init__(self, monkeypatch):
        self.now = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
        clock = self

        class At(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.now
        monkeypatch.setattr(meeting_token, "datetime", At)

    def __call__(self):
        return self.now.timestamp()


def _redis_users(redis, clock, ttl):
    """As boot/wiring.py makes it."""
    return BotRedisUsers(redis, "redis://:service@redis:6379/0", secret="redis-secret",
                         max_age_sec=ttl + BOT_REDIS_USER_SLACK_S, now=clock)


@pytest.mark.parametrize("operator_ttl", [None, "18000", "86400"])
async def test_an_eight_hour_bot_keeps_its_redis_user_and_token_while_later_bots_start(monkeypatch, operator_ttl):
    """The users of ended bots are removed as a later bot starts. This one is let in at the last moment of its
    waiting room, stays 8 hours and hangs until its process deadline: it must have both to the end."""
    if operator_ttl:
        monkeypatch.setenv("MEETING_TOKEN_TTL_SECONDS", operator_ttl)
    clock, redis, repo = _Clock(monkeypatch), FakeAsyncRedis(), InMemoryMeetingRepo()
    users = _redis_users(redis, clock, int(operator_ttl or 18000))
    _rollout(monkeypatch, capture={"maxActiveMs": 8 * HOUR})
    env, _ = await _start(native="long-meet-one", repo=repo, redis_grant=users.grant)
    given = json.loads(env["VEXA_BOT_CONFIG"])
    user = urlsplit(given["redisUrl"]).username
    assert user in redis.users
    began = clock.now
    last = timedelta(milliseconds=900_000 + 8 * HOUR + PROCESS_DEADLINE_MARGIN_MS)
    for n, after in enumerate((timedelta(hours=6, minutes=1), timedelta(hours=8), last)):
        clock.now = began + after
        await _start(native=f"later-meet-{n}", repo=repo, redis_grant=users.grant)
        assert user in redis.users, after
        redis.users.clear()                       # a Redis restart keeps it too
        await users.restore()
        assert user in redis.users, after
        assert meeting_token.admit_session(given["token"], session_uid=given["connectionId"], secret=SECRET)
    clock.now = began + timedelta(hours=26)       # the end of the longest of the three, and its hour of slack
    await _start(native="much-later-meet", repo=repo, redis_grant=users.grant)
    assert user not in redis.users
    with pytest.raises(meeting_token.InvalidMeetingToken, match="expired"):
        meeting_token.admit_session(given["token"], session_uid=given["connectionId"], secret=SECRET)


async def test_a_user_of_an_ordinary_launch_is_kept_as_long_as_before(monkeypatch):
    clock, redis, repo = _Clock(monkeypatch), FakeAsyncRedis(), InMemoryMeetingRepo()
    users = _redis_users(redis, clock, 18000)
    env, _ = await _start(native="first-meet-one", repo=repo, redis_grant=users.grant)
    user = urlsplit(json.loads(env["VEXA_BOT_CONFIG"])["redisUrl"]).username
    assert redis.index[user].count("|") == 2
    clock.now += timedelta(hours=6)
    await _start(native="next-meet-one", repo=repo, redis_grant=users.grant)
    assert user in redis.users
    clock.now += timedelta(seconds=1)
    await _start(native="last-meet-one", repo=repo, redis_grant=users.grant)
    assert user not in redis.users
