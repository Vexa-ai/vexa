"""Join bundles: the rollout rule picks which join module a new bot runs, and the row records it.

Drives ``bot_spawn.join_bundle`` (the rule), the shipped ``request_bot`` over the in-memory fakes
(the invocation carries ``joinBundle`` and conforms to invocation.v1; ``meeting.data`` records the
pick), and the lifecycle machine (the bot's ``join_bundle`` report lands at ``meeting.data``).
"""
from __future__ import annotations

import json

import pytest

from meeting_api.bot_spawn import join_bundle, request_bot
from meeting_api.bot_spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from meeting_api.bot_spawn.join_bundle import (
    JoinBundleSelector, Selection, SpawnContext, arm_bucket, select, selector_from_env,
)
from meeting_api.lifecycle.machine import sanitize_join_bundle

PREFIX = "join-bundles/"
SECRET = "test-admin-token"


def ptr(n: str) -> dict:
    sha = n * 64
    return {"id": sha[:16], "sha256": sha, "sig": "c2ln", "key": f"{PREFIX}{sha}.js"}


A, B = ptr("a"), ptr("b")


def doc(rules=(), default=None, revision=3) -> dict:
    return {"schema": "join-rollout.v1", "revision": revision, "default": default, "rules": list(rules)}


def ctx(room="abc-defg-hij", user=7, platform="google_meet", workspace=None) -> SpawnContext:
    return SpawnContext(platform=platform, native_meeting_id=room, user_id=user, workspace_id=workspace)


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────

def test_no_document_or_no_rule_is_the_image_join():
    assert select(None, ctx(), prefix=PREFIX) == Selection(None, None, None)
    assert select(doc(), ctx(), prefix=PREFIX) == Selection(None, None, 3)


def test_a_pageless_bot_never_gets_a_bundle():
    d = doc(default=A)
    assert select(d, ctx(platform="voice_note"), prefix=PREFIX).pointer is None
    assert select(d, ctx(platform="vexa_call"), prefix=PREFIX).pointer is None


def test_test_rooms_users_and_workspaces_match_any_listed():
    d = doc(rules=[
        {"name": "test-rooms", "match": {"rooms": ["our-test-room"]}, "bundle": A},
        {"name": "staff", "match": {"users": [1, 2], "workspaces": ["ws-vexa"]}, "bundle": B},
    ])
    assert select(d, ctx(room="our-test-room"), prefix=PREFIX).record() == {"bundle": A["id"], "rule": "test-rooms", "revision": 3}
    assert select(d, ctx(user=2), prefix=PREFIX).pointer["id"] == B["id"]
    assert select(d, ctx(workspace="ws-vexa"), prefix=PREFIX).pointer["id"] == B["id"]
    assert select(d, ctx(user=99), prefix=PREFIX).pointer is None


def test_first_matching_rule_wins_then_default():
    d = doc(rules=[
        {"name": "control", "match": {"rooms": ["r1"]}, "bundle": None},
        {"name": "everyone", "bundle": A},
    ], default=B)
    pinned = select(d, ctx(room="r1"), prefix=PREFIX)
    assert (pinned.pointer, pinned.rule) == (None, "control"), "a null bundle pins the image's join"
    assert select(d, ctx(room="r2"), prefix=PREFIX).rule == "everyone"
    assert select(doc(default=B), ctx(), prefix=PREFIX).record() == {"bundle": B["id"], "rule": "default", "revision": 3}


def test_platform_filter():
    d = doc(rules=[{"name": "meet-only", "platforms": ["google_meet"], "bundle": A}])
    assert select(d, ctx(platform="google_meet"), prefix=PREFIX).pointer is not None
    assert select(d, ctx(platform="teams"), prefix=PREFIX).pointer is None


def test_percent_split_is_stable_per_room_and_close_to_the_share():
    d = doc(rules=[{"name": "ab-30", "percent": 30, "bundle": A}])
    rooms = [f"room-{i}" for i in range(4000)]
    picked = [select(d, ctx(room=r), prefix=PREFIX).pointer is not None for r in rooms]
    share = sum(picked) / len(rooms)
    assert 0.27 < share < 0.33, share
    again = [select(d, ctx(room=r), prefix=PREFIX).pointer is not None for r in rooms]
    assert picked == again, "the same room lands in the same arm on every spawn (respawns, continues)"
    assert select(doc(rules=[{"name": "x", "percent": 0, "bundle": A}]), ctx(), prefix=PREFIX).pointer is None
    assert select(doc(rules=[{"name": "x", "percent": 100, "bundle": A}]), ctx(), prefix=PREFIX).pointer is not None


def test_by_user_keys_the_split_on_the_person():
    d = doc(rules=[{"name": "per-user", "percent": 50, "by": "user", "bundle": A}])
    for user in range(50):
        arms = {select(d, ctx(room=f"r{i}", user=user), prefix=PREFIX).pointer is not None for i in range(20)}
        assert len(arms) == 1, "every meeting of one person lands in the same arm"


def test_two_rules_split_independently():
    same = sum((arm_bucket("one", f"google_meet:r{i}") < 50) == (arm_bucket("two", f"google_meet:r{i}") < 50)
               for i in range(2000))
    assert 800 < same < 1200


@pytest.mark.parametrize("bad", [
    {**A, "key": "elsewhere/" + "a" * 64 + ".js"},
    {**A, "id": "b" * 16},
    {**A, "sha256": "not-hex"},
    {**A, "sig": ""},
    "a string",
])
def test_a_malformed_pointer_skips_its_rule(bad):
    d = doc(rules=[{"name": "bad", "bundle": bad}, {"name": "good", "bundle": B}])
    assert select(d, ctx(), prefix=PREFIX).rule == "good"
    assert select(doc(default=bad), ctx(), prefix=PREFIX).pointer is None


def test_malformed_rules_are_skipped_not_raised():
    d = doc(rules=[None, {"bundle": A}, {"name": "has space", "bundle": A}, {"name": "p", "percent": 101, "bundle": A},
                   {"name": "ok", "bundle": B}])
    assert select(d, ctx(), prefix=PREFIX).rule == "ok"


# ── the selector: reads the document at most every TTL, keeps the last good one ───────────────────

class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_selector(store: dict, clock: Clock, fail=None):
    reads = []

    async def read(key):
        reads.append(key)
        if fail and fail[0]:
            raise RuntimeError("bucket down")
        v = store.get(key)
        return None if v is None else json.dumps(v).encode()

    def presign(key, ttl):
        return f"https://objects.example.com/bucket/{key}?X-Amz-Expires={ttl}"

    return JoinBundleSelector(prefix=PREFIX, read=read, presign=presign, clock=clock), reads


async def test_selector_rereads_after_ttl_and_hands_out_a_presigned_ref():
    store, clock = {f"{PREFIX}rollout.json": doc(default=A)}, Clock()
    sel, reads = make_selector(store, clock)
    ref, s = await sel.pick(ctx())
    assert ref == {"id": A["id"], "url": f"https://objects.example.com/bucket/{A['key']}?X-Amz-Expires=900",
                   "sha256": A["sha256"], "sig": A["sig"]}
    store[f"{PREFIX}rollout.json"] = doc(default=None, revision=4)   # rollback
    clock.t = 5
    assert (await sel.pick(ctx()))[0] is not None and len(reads) == 1, "within the TTL: no re-read"
    clock.t = 11
    ref, s = await sel.pick(ctx())
    assert ref is None and s.revision == 4 and len(reads) == 2, "the rollback reaches the next spawn"


async def test_an_unreadable_document_keeps_the_last_good_one():
    store, clock, fail = {f"{PREFIX}rollout.json": doc(default=A)}, Clock(), [False]
    sel, _ = make_selector(store, clock, fail)
    assert (await sel.pick(ctx()))[0] is not None
    fail[0] = True
    clock.t = 20
    assert (await sel.pick(ctx()))[0] is not None, "a bucket blip does not flip every bot back"
    fresh, _ = make_selector(store, Clock(), [True])
    assert (await fresh.pick(ctx()))[0] is None, "nothing read yet: the image's join"


async def test_a_document_of_another_schema_is_refused():
    store, clock = {f"{PREFIX}rollout.json": {"schema": "other", "default": A}}, Clock()
    sel, _ = make_selector(store, clock)
    assert (await sel.pick(ctx()))[0] is None


async def test_presign_failure_is_the_image_join():
    async def read(key):
        return json.dumps(doc(default=A)).encode()

    def presign(key, ttl):
        raise RuntimeError("no credentials")

    ref, s = await JoinBundleSelector(prefix=PREFIX, read=read, presign=presign).pick(ctx())
    assert ref is None and s.pointer is None and "presign failed" in s.rule


def test_selector_from_env():
    class Storage:
        async def get(self, key):
            raise KeyError(key)

        def presign_get(self, key, ttl):
            return key

    assert selector_from_env(Storage(), {}) is None
    assert selector_from_env(Storage(), {"VEXA_JOIN_BUNDLE_PREFIX": "join-bundles/"}).prefix == "join-bundles/"
    for bad in ("join-bundles", "/join-bundles/", "a/../b/"):
        with pytest.raises(ValueError):
            selector_from_env(Storage(), {"VEXA_JOIN_BUNDLE_PREFIX": bad})


async def test_selector_from_env_reads_a_missing_document_as_none():
    class NoSuchKey(Exception):
        response = {"Error": {"Code": "NoSuchKey"}}

    class Storage:
        async def get(self, key):
            raise NoSuchKey()

        def presign_get(self, key, ttl):
            return key

    sel = selector_from_env(Storage(), {"VEXA_JOIN_BUNDLE_PREFIX": PREFIX})
    ref, s = await sel.pick(ctx())
    assert ref is None and s == Selection(None, None, None)


# ── the spawn: the invocation carries joinBundle, the row records the pick ───────────────────────

@pytest.fixture
def stt_env(monkeypatch):
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "https://stt.vexa.ai")
    monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "tok-test")
    yield
    join_bundle.configure(None)


async def spawn(repo, runtime, room="our-test-room", platform="google_meet", **kw):
    return await request_bot(repo, runtime, user_id=7, platform=platform, native_meeting_id=room,
                             redis_url="redis://redis:6379/0", meeting_api_url="http://meeting-api:8080",
                             token_secret=SECRET, **kw)


async def test_spawn_sends_the_picked_bundle_and_records_the_pick(stt_env):
    sel, _ = make_selector({f"{PREFIX}rollout.json": doc(rules=[
        {"name": "test-rooms", "match": {"rooms": ["our-test-room"]}, "bundle": A}])}, Clock())
    join_bundle.configure(sel)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    meeting = await spawn(repo, runtime)
    inv = json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
    assert inv["joinBundle"]["id"] == A["id"] and inv["joinBundle"]["sha256"] == A["sha256"]
    assert inv["joinBundle"]["url"].startswith("https://objects.example.com/bucket/join-bundles/")
    row = await repo.get_meeting(meeting["id"])
    assert row["data"]["join_bundle_selection"] == {"bundle": A["id"], "rule": "test-rooms", "revision": 3}

    other = await spawn(repo, runtime, room="customer-room")
    inv2 = json.loads(runtime.specs[1]["env"]["VEXA_BOT_CONFIG"])
    assert "joinBundle" not in inv2
    row2 = await repo.get_meeting(other["id"])
    assert row2["data"]["join_bundle_selection"] == {"bundle": None, "rule": None, "revision": 3}


async def test_without_a_rollout_the_spawn_is_unchanged(stt_env):
    join_bundle.configure(None)
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    meeting = await spawn(repo, runtime)
    assert "joinBundle" not in json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
    assert "join_bundle_selection" not in (await repo.get_meeting(meeting["id"]))["data"]


async def test_a_selector_fault_never_fails_the_spawn(stt_env):
    class Broken:
        async def pick(self, c):
            raise RuntimeError("boom")

    join_bundle.configure(Broken())  # type: ignore[arg-type]
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    meeting = await spawn(repo, runtime)
    assert meeting["status"] == "requested"
    assert "joinBundle" not in json.loads(runtime.specs[0]["env"]["VEXA_BOT_CONFIG"])
    assert (await repo.get_meeting(meeting["id"]))["data"]["join_bundle_selection"]["error"] == "RuntimeError"


# ── the bot's report lands at meeting.data.join_bundle ───────────────────────────────────────────

def test_the_bot_report_is_kept_bounded():
    assert sanitize_join_bundle({"version": "baked-in", "source": "baked", "requested": "a" * 16,
                                 "fallback_reason": "bad_signature", "detail": "x" * 1000, "evil": {"a": 1},
                                 "load_ms": 12}) == {
        "version": "baked-in", "source": "baked", "requested": "a" * 16, "fallback_reason": "bad_signature",
        "detail": "x" * 300, "load_ms": 12}
    assert sanitize_join_bundle(None) is None
    assert sanitize_join_bundle({"source": "bundle"}) is None
    assert "load_ms" not in sanitize_join_bundle({"version": "v", "load_ms": True})


def test_the_machine_persists_the_report_from_any_event():
    from meeting_api.lifecycle import LifecycleSink, MeetingStore

    sink = LifecycleSink(store=MeetingStore())
    sink.apply({"connection_id": "c1", "status": "joining"})
    sink.apply({"connection_id": "c1", "status": "awaiting_admission",
                "join_bundle": {"version": A["id"], "source": "bundle", "requested": A["id"], "key_id": "k"}})
    rec = sink.apply({"connection_id": "c1", "status": "active"})
    assert rec.data["join_bundle"] == {"version": A["id"], "source": "bundle", "requested": A["id"], "key_id": "k"}
    rec = sink.apply({"connection_id": "c1", "status": "completed", "join_bundle": "garbage"})
    assert rec.data["join_bundle"]["version"] == A["id"], "a malformed later report keeps the good one"


def test_presigned_bundle_url_is_sigv4():
    pytest.importorskip("boto3")
    from meeting_api.recordings.adapters import S3Storage

    url = S3Storage(bucket="vexa", endpoint_url="http://storage:9000", access_key="k",
                    secret_key="s").presign_get("join-bundles/" + "a" * 64 + ".js", 900)
    path, query = url.split("?", 1)
    assert path == "http://storage:9000/vexa/join-bundles/" + "a" * 64 + ".js"
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in query and "X-Amz-Expires=900" in query
    assert "AWSAccessKeyId=" not in query
