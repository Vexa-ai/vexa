"""A meeting bot connects to Redis as a user of its own session — never with the service connection.

The user may append to ``transcription_segments`` and use its own meeting's live-update and command
channels, with the six commands the bot sends; the spawn hands the bot that user's URL; a user that
cannot be defined fails the spawn; the user goes when the session reaches a terminal state; users
Redis lost on a restart are defined again with the same (derived) password. The exact rules were
checked against Valkey 8 with the bot image's own client.
"""
from __future__ import annotations

import json
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.workload_redis import (
    INDEX_KEY,
    BotRedisError,
    BotRedisUsers,
    acl_rules,
    user_for,
)

SECRET = "test-admin-token"
SERVICE_URL = "redis://:service-password@redis:6379/0"


class FakeAsyncRedis:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.users: dict[str, list[str]] = {}
        self.index: dict[str, str] = {}
        self.run_id = "r1"
        self.keys: dict[str, str] = {}

    async def info(self, section):
        assert section == "server"
        return {"run_id": self.run_id}

    async def execute_command(self, *args):
        if self.fail:
            raise ConnectionError("redis down")
        if args[:2] == ("ACL", "SETUSER"):
            self.users[args[2]] = list(args[3:])
            return "OK"
        if args[:2] == ("ACL", "DELUSER"):
            return 1 if self.users.pop(args[2], None) is not None else 0
        if args[:2] == ("ACL", "GETUSER"):
            return self.users.get(args[2])
        raise AssertionError(f"unexpected command {args}")

    async def set(self, key, value):
        self.keys[key] = value

    async def exists(self, key):
        return int(key in self.keys or (key == INDEX_KEY and bool(self.index)))

    async def hset(self, key, field, value):
        assert key == INDEX_KEY
        self.index[field] = value

    async def hgetall(self, key):
        return dict(self.index)

    async def hdel(self, key, field):
        self.index.pop(field, None)


def _users(r, now=lambda: 1000.0):
    return BotRedisUsers(r, SERVICE_URL, secret=SECRET, max_age_sec=3600, now=now)


def test_the_rules_name_the_stream_and_the_meetings_two_channels_only():
    rules = acl_rules(42, "pw")
    assert rules[:3] == ["reset", "on", ">pw"]
    assert [r for r in rules if r.startswith("~")] == ["~transcription_segments"]
    assert [r for r in rules if r.startswith("&")] == ["&tc:meeting:42:mutable", "&bot_commands:meeting:42"]
    assert sorted(r[1:] for r in rules if r.startswith("+")) == sorted(
        ["xadd", "publish", "subscribe", "unsubscribe", "ping", "quit"])


def test_a_bot_may_read_its_own_voice_note_stream_and_nothing_else():
    # A selector: XREAD is granted on the meeting's own voice-note stream alone, read-only, so the
    # bot can never read transcription_segments (the root grant) nor another meeting's audio.
    rules = acl_rules(42, "pw")
    selectors = [r for r in rules if r.startswith("(")]
    assert selectors == ["(%R~voice_note:meeting:42:audio +xread)"]
    assert "+xread" not in rules


async def test_grant_defines_the_user_and_hands_back_its_url():
    r = FakeAsyncRedis()
    url = await _users(r).grant("conn-a", 42)
    parts = urlsplit(url)
    assert parts.username == user_for("conn-a") and parts.hostname == "redis" and parts.path == "/0"
    assert "service-password" not in url
    assert r.users[user_for("conn-a")] == acl_rules(42, parts.password)
    assert r.index[user_for("conn-a")] == "conn-a|42|1000"


async def test_a_user_that_cannot_be_defined_is_an_error():
    with pytest.raises(BotRedisError):
        await _users(FakeAsyncRedis(fail=True)).grant("conn-a", 42)


async def test_revoke_and_age_expiry():
    r = FakeAsyncRedis()
    users = _users(r, now=lambda: 0.0)
    await users.grant("conn-old", 1)
    await users.grant("conn-a", 2)
    await users.revoke("conn-a")
    assert user_for("conn-a") not in r.users and user_for("conn-a") not in r.index
    # the next spawn, past the max age, removes what no terminal callback did
    await _users(r, now=lambda: 4000.0).grant("conn-new", 3)
    assert set(r.users) == {user_for("conn-new")}


async def test_restore_defines_again_what_redis_lost_with_the_same_password():
    r = FakeAsyncRedis()
    url = await _users(r).grant("conn-a", 42)
    r.users.clear()
    assert await _users(r).restore() == 1
    assert r.users[user_for("conn-a")] == acl_rules(42, urlsplit(url).password)
    assert await _users(r).restore() == 0


async def test_a_redis_restart_is_noticed_on_the_next_tick():
    r = FakeAsyncRedis()
    users = _users(r)
    await users.grant("conn-a", 42)
    assert await users.restore_if_restarted() == 0          # first look: nothing lost
    r.users.clear()
    assert await users.restore_if_restarted() == 0          # same process: one INFO, nothing else
    r.run_id = "r2"                                         # a restart
    assert await users.restore_if_restarted() == 1
    assert user_for("conn-a") in r.users


async def test_a_redis_that_came_back_empty_defines_the_running_sessions_users_again():
    """Redis restarted without its data: the index went with the users, so the users of the
    sessions the meetings table holds as running are defined again, with the same password."""
    r = FakeAsyncRedis()
    url = await _users(r).grant("conn-a", 42)
    r.users.clear()
    r.index.clear()
    r.keys.clear()                                  # Redis lost all its data

    async def running():
        return [("conn-a", 42)]

    users = BotRedisUsers(r, SERVICE_URL, secret=SECRET, max_age_sec=3600, now=lambda: 2000.0,
                          running_sessions=running)
    assert await users.restore() == 1
    assert r.users[user_for("conn-a")] == acl_rules(42, urlsplit(url).password)
    assert r.index[user_for("conn-a")] == "conn-a|42|2000"
    assert await users.restore() == 0


async def test_a_redis_that_kept_its_data_takes_no_user_from_the_meetings_table():
    """A start or a restart with Redis's data intact: a user the age sweep removed stays removed."""
    r = FakeAsyncRedis()
    await _users(r).grant("conn-a", 42)
    await _users(r).revoke("conn-a")
    asked = []

    async def running():
        asked.append(1)
        return [("conn-a", 42)]

    users = BotRedisUsers(r, SERVICE_URL, secret=SECRET, max_age_sec=3600, running_sessions=running)
    assert await users.restore() == 0
    assert asked == [] and r.users == {} and r.index == {}


async def test_a_session_that_ends_during_the_rebuild_keeps_no_user():
    r = FakeAsyncRedis()
    answers = [[("conn-a", 42), ("conn-b", 43)], [("conn-b", 43)]]

    async def running():
        return answers.pop(0)

    users = BotRedisUsers(r, SERVICE_URL, secret=SECRET, max_age_sec=3600, running_sessions=running)
    await users.restore()
    assert set(r.users) == {user_for("conn-b")} and set(r.index) == {user_for("conn-b")}


async def test_the_running_sessions_are_the_newest_of_each_running_meeting():
    repo = InMemoryMeetingRepo()
    live = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="a", data={})
    done = await repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="b", data={})
    repo._meetings[done["id"]]["status"] = "completed"
    await repo.create_session(meeting_id=live["id"], session_uid="old")
    await repo.create_session(meeting_id=live["id"], session_uid="new")
    await repo.create_session(meeting_id=done["id"], session_uid="ended")
    assert await repo.list_running_sessions() == [("new", live["id"])]


# ── the spawn and the session's end ─────────────────────────────────────────────────────────────

def _app(r, monkeypatch):
    monkeypatch.setenv("MEETING_TOKEN_SECRET", SECRET)
    runtime = FakeRuntimeClient()
    client = TestClient(create_app(meeting_repo=InMemoryMeetingRepo(), runtime=runtime,
                                   token_secret=SECRET, bot_redis=_users(r)))
    return client, runtime


def test_the_bot_is_handed_its_sessions_user_and_loses_it_at_the_end(monkeypatch):
    r = FakeAsyncRedis()
    client, runtime = _app(r, monkeypatch)
    resp = client.post("/bots", headers={"x-user-id": "7"},
                       json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert resp.status_code == 201, resp.text
    inv = json.loads(runtime.specs[-1]["env"]["VEXA_BOT_CONFIG"])
    assert urlsplit(inv["redisUrl"]).username == user_for(inv["connectionId"])
    assert "service-password" not in json.dumps(runtime.specs[-1])
    auth = {"Authorization": f"Bearer {inv['token']}"}
    for status in ("joining", "active"):
        assert client.post("/bots/internal/callback/lifecycle", headers=auth,
                           json={"connection_id": inv["connectionId"], "status": status}).status_code == 200
    assert user_for(inv["connectionId"]) in r.users
    assert client.post("/bots/internal/callback/lifecycle", headers=auth,
                       json={"connection_id": inv["connectionId"], "status": "completed",
                             "exit_code": 0, "completion_reason": "stopped"}).status_code == 200
    assert user_for(inv["connectionId"]) not in r.users


def test_a_spawn_whose_redis_user_cannot_be_defined_fails_without_a_workload(monkeypatch):
    client, runtime = _app(FakeAsyncRedis(fail=True), monkeypatch)
    resp = client.post("/bots", headers={"x-user-id": "7"},
                       json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert resp.status_code == 502
    assert runtime.specs == []
