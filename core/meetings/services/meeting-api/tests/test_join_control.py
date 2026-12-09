"""Join control: the per-launch choice of @vexa/join bundle, join_policy and bot rule.

Pure: the rollout document is handed in (or read through an injected reader), no object store.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from meeting_api import join_control as jc
from meeting_api.lifecycle.machine import LifecycleSink, sanitize_join_bundle

REPO = Path(__file__).resolve().parents[5]

BUNDLE = {"sha256": "a" * 64, "api": 1, "signature": "c2ln", "key_id": "dev-1",
          "key": "join-bundles/bundles/" + "a" * 64 + ".js"}


def doc(**over):
    d = {
        "schema": "join-rollout.v1", "rev": 4,
        "bundles": {"b-2": BUNDLE},
        "default": {"bundle": "baked"},
        "variants": [],
        "test_rooms": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}],
    }
    d.update(over)
    return d


def pick(d, *, user_id=1, platform="google_meet", native="abc-defg-hij", workspace=None, env=None):
    return jc.choose(d, user_id=user_id, platform=platform, native_meeting_id=native,
                     workspace_id=workspace, env=env or {})


# ── bounds ────────────────────────────────────────────────────────────────────────────────────

def test_bounds_are_the_modules_table_byte_for_byte():
    contract = REPO / "core/meetings/contracts/invocation.v1/join-policy.bounds.json"
    module = REPO / "core/meetings/modules/join/src/join-policy.bounds.json"
    assert contract.read_bytes() == module.read_bytes()
    assert jc.BOUNDS == json.loads(contract.read_text())


# ── policy ────────────────────────────────────────────────────────────────────────────────────

def test_policy_in_bounds_is_kept():
    p, problems = jc.normalize_policy({"google_meet": {"maxKnocks": 7, "reknockBackoffMs": [1000, 2000]},
                                       "teams": {"avModalTries": 4}})
    assert problems == []
    assert p == {"google_meet": {"maxKnocks": 7, "reknockBackoffMs": [1000, 2000]}, "teams": {"avModalTries": 4}}


@pytest.mark.parametrize("bad", [
    {"google_meet": {"maxKnocks": 0}},
    {"google_meet": {"maxKnocks": "7"}},
    {"google_meet": {"maxKnocks": True}},
    {"google_meet": {"reknockBackoffMs": [200000]}},
    {"google_meet": {"nope": 1}},
    {"webex": {"x": 1}},
])
def test_policy_out_of_bounds_is_dropped_and_named(bad):
    p, problems = jc.normalize_policy(bad)
    assert p == {} or all(not v for v in p.values())
    assert problems and all(isinstance(x, str) for x in problems)


def test_legacy_env_becomes_the_policy():
    p = jc.legacy_policy_from_env({"VEXA_GOOGLE_JOIN_MAX_KNOCKS": "5",
                                   "VEXA_GOOGLE_REKNOCK_BACKOFF_MS": "1000,2000"})
    assert p["google_meet"]["maxKnocks"] == 5
    assert p["google_meet"]["reknockBackoffMs"] == [1000, 2000]


# ── bot rule ──────────────────────────────────────────────────────────────────────────────────

def test_bot_rule_validates():
    assert jc.normalize_bots({"order": ["company", "guest"], "company_use": "all"}) == (
        {"order": ["company", "guest"], "company_use": "all"}, [])
    rule, problems = jc.normalize_bots({"order": ["robot"], "company_use": "everyone"})
    assert problems


# ── choice ────────────────────────────────────────────────────────────────────────────────────

def test_no_rollout_is_the_builtin_default():
    c = pick(None, env={"VEXA_GOOGLE_JOIN_MAX_KNOCKS": "5", "VEXA_COMPANY_BOT_USE": "all"})
    assert (c.variant, c.reason, c.bundle) == ("default", "no_rollout", "baked")
    assert c.policy["google_meet"]["maxKnocks"] == 5
    assert c.bots == {"order": ["own", "company", "guest"], "company_use": "all"}


def test_default_pointer_names_the_bundle():
    c = pick(doc(default={"bundle": "b-2"}))
    assert (c.variant, c.reason, c.bundle, c.rollout_rev) == ("default", "default", "b-2", 4)
    assert c.bundle_entry == BUNDLE


def test_test_room_variant_at_100_percent_takes_test_rooms_only():
    d = doc(variants=[{"name": "canary", "bundle": "b-2", "percent": 100, "match": {"test_rooms": True},
                       "policy": {"google_meet": {"maxKnocks": 3}}}])
    room = pick(d)
    assert (room.variant, room.reason, room.bundle) == ("canary", "test_room", "b-2")
    assert room.policy == {"google_meet": {"maxKnocks": 3}}
    other = pick(d, native="zzz-zzzz-zzz")
    assert (other.variant, other.bundle) == ("default", "baked")


def test_rollback_is_the_pointer_flipping_back():
    d = doc(variants=[{"name": "canary", "bundle": "b-2", "percent": 100, "match": {"test_rooms": True}}])
    assert pick(d).bundle == "b-2"
    d["variants"] = []
    assert pick(d).bundle == "baked"


def test_percentage_is_stable_and_roughly_proportional():
    d = doc(variants=[{"name": "half", "bundle": "b-2", "percent": 50, "match": {"everyone": True}}])
    picks = [pick(d, user_id=u, native=f"m-{u}").variant for u in range(2000)]
    share = picks.count("half") / len(picks)
    assert 0.45 < share < 0.55
    assert [pick(d, user_id=u, native=f"m-{u}").variant for u in range(50)] == picks[:50]


def test_user_workspace_and_platform_filters():
    d = doc(variants=[
        {"name": "zoom-only", "percent": 100, "match": {"everyone": True, "platforms": ["zoom"]}},
        {"name": "for-7", "percent": 100, "match": {"users": [7]}},
        {"name": "acme", "percent": 100, "match": {"workspaces": ["ws-acme"]}},
    ])
    assert pick(d, platform="zoom", native="1").variant == "zoom-only"
    assert pick(d, user_id=7, native="x").reason == "user"
    assert pick(d, user_id=8, native="x", workspace="ws-acme").reason == "workspace"
    assert pick(d, user_id=8, native="x").variant == "default"


def test_variant_inherits_from_default_and_unknown_bundle_runs_baked():
    d = doc(default={"bundle": "b-2", "policy": {"teams": {"avModalTries": 9}},
                     "bots": {"order": ["guest"], "company_use": "none"}},
            variants=[{"name": "ghost", "bundle": "b-9", "percent": 100, "match": {"everyone": True}}])
    c = pick(d)
    assert c.bundle == "baked" and any("b-9" in p for p in c.problems)
    assert c.policy == {"teams": {"avModalTries": 9}}
    assert c.bots == {"order": ["guest"], "company_use": "none"}


def test_record_is_what_lands_in_meetings_data():
    c = pick(doc(default={"bundle": "b-2"}))
    c.bot_kind = "guest"
    rec = c.record()
    assert rec["variant"] == "default" and rec["rollout_rev"] == 4
    assert rec["bundle"] == {"version": "b-2", "sha256": "a" * 64}
    assert rec["bot_kind"] == "guest" and len(rec["policy_sha256"]) == 16
    json.dumps(rec)


# ── the store ────────────────────────────────────────────────────────────────────────────────

def test_rollout_is_cached_and_unreadable_is_default():
    reads = []
    now = [0.0]

    def reader(key):
        reads.append(key)
        return json.dumps(doc()).encode()

    ctl = jc.JoinControl(bucket="b", endpoint_url=None, access_key=None, secret_key=None,
                         reader=reader, clock=lambda: now[0], ttl_s=30)
    assert ctl.rollout()["rev"] == 4
    ctl.rollout()
    assert reads == [jc.ROLLOUT_KEY]
    now[0] = 31
    ctl.rollout()
    assert len(reads) == 2

    def broken(_key):
        raise OSError("store down")

    bad = jc.JoinControl(bucket="b", endpoint_url=None, access_key=None, secret_key=None, reader=broken)
    assert bad.rollout() is None
    wrong = jc.JoinControl(bucket="b", endpoint_url=None, access_key=None, secret_key=None,
                           reader=lambda _k: b'{"schema": "other"}')
    assert wrong.rollout() is None


def test_off_unless_enabled():
    assert not jc.enabled({})
    assert jc.enabled({"VEXA_JOIN_CONTROL": "on"})


# ── what the bot reports back ────────────────────────────────────────────────────────────────

def test_bot_join_bundle_report_lands_in_data():
    report = {"source": "baked", "version": "baked", "requested": {"version": "b-2", "sha256": "a" * 64},
              "fallback": "bad_signature", "fallback_detail": "x" * 2000, "load_ms": 12, "junk": {"a": 1}}
    clean = sanitize_join_bundle(report)
    assert clean["fallback"] == "bad_signature" and len(clean["fallback_detail"]) == 500
    assert "junk" not in clean
    assert sanitize_join_bundle({"source": "elsewhere"}) is None

    m = LifecycleSink()
    rec = m.apply({"connection_id": "s-1", "status": "joining", "join_bundle": report})
    assert rec.data["join_bundle"]["fallback"] == "bad_signature"
    assert rec.data["join_bundle"]["requested"] == {"version": "b-2", "sha256": "a" * 64}


# ── meeting-api's own joining retries live in the same join_policy ─────────────────────────────

def test_meet_respawn_reads_the_launch_policy_then_env_then_default(monkeypatch):
    from meeting_api.lifecycle import meet_respawn

    for k in ("VEXA_MEET_RESPAWN_PODS", "VEXA_MEET_RESPAWN_DELAYS_S", "VEXA_MEET_RESPAWN_WINDOW_S"):
        monkeypatch.delenv(k, raising=False)
    d = meet_respawn.policy()
    assert (d.pods, d.delays_s, d.window_s) == (3, (30.0, 60.0), 900.0)

    monkeypatch.setenv("VEXA_MEET_RESPAWN_PODS", "2")
    monkeypatch.setenv("VEXA_MEET_RESPAWN_DELAYS_S", "10,20")
    assert meet_respawn.policy().pods == 2 and meet_respawn.policy().delays_s == (10.0, 20.0)

    data = {"join_control": {"policy": {"google_meet": {"respawnPods": 4, "respawnDelaysMs": [5000]}}}}
    p = meet_respawn.launch_policy(data)
    assert (p.pods, p.delays_s, p.window_s) == (4, (5.0,), 900.0)
    assert meet_respawn.qualifies("google_meet", False, {"google_meet": {"respawnPods": 1}}) is False


def test_legacy_env_carries_the_respawn_into_the_policy():
    p = jc.legacy_policy_from_env({"VEXA_MEET_RESPAWN_PODS": "5", "VEXA_MEET_RESPAWN_WINDOW_S": "600",
                                   "VEXA_MEET_RESPAWN_DELAYS_S": "15,45"})
    assert p == {"google_meet": {"respawnPods": 5, "respawnWindowMs": 600000, "respawnDelaysMs": [15000, 45000]}}
    assert jc.normalize_policy(p)[1] == []
    assert jc.normalize_policy({"google_meet": {"respawnPods": 9}})[1]


def test_retry_layer_reads_the_policy():
    from meeting_api.lifecycle.retry import RetryPolicy

    d = RetryPolicy.from_join_policy(None)
    assert (d.max_attempts, d.backoff) == (3, [30.0, 120.0, 300.0])
    p = RetryPolicy.from_join_policy({"retry": {"maxAttempts": 5, "backoffMs": [1000]}})
    assert (p.max_attempts, p.delay_for(3)) == (5, 1.0)
    assert jc.normalize_policy({"retry": {"maxAttempts": 11}})[1]
