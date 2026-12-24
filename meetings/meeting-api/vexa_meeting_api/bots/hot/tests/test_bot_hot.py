"""Hot bots (bot_hot, contract bot-hot.v1): the choice, the signed store, the automatic stop, and what a
spawn sends and records.

OFFLINE: an injected source (FakeHotSource), the in-memory repo and runtime. Keys are made here.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from jsonschema import Draft202012Validator

from vexa_meeting_api.bots.hot import signed as signed_hot
from vexa_meeting_api.bots.hot import autostop, deployment, verdict_watch
from vexa_meeting_api.bots.hot.autostop.verdict import _worse
from vexa_meeting_api.bots.hot.bounds import BOUNDS, SETTING_BOUNDS, _value_ok, normalize, not_hot
from vexa_meeting_api.bots.hot.choice import Choice, choose, newer_used
from vexa_meeting_api.bots.hot.deployment import at_boot, default_hot_bots
from vexa_meeting_api.bots.hot.fakes import FakeHotSource as Source
from vexa_meeting_api.bots.hot.hot_bots import HotBots
from vexa_meeting_api.bots.hot.launch_config import ENV_VAR, launch_document
from vexa_meeting_api.bots.hot.report import sanitize_report
from vexa_meeting_api.bots.hot.rollout import ROLLOUT_RETRY_S, ROLLOUT_TTL_S, usable
from vexa_meeting_api.bots.hot.rollout_memory import REMEMBER_AGAIN_S
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.bots.hot.run_shape import IMAGE_RUN
from vexa_meeting_api.bots.hot.source import BuiltIn, ENV_SOURCE, load_source
from vexa_meeting_api.bots.hot.verdict_watch import AUTOSTOP_RETRY_S, AUTOSTOP_TTL_S, VERDICT_GOOD_FOR_S
from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn import hot_launches as kept_launches
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.ports import merge_data
from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.lifecycle.sink import LifecycleSink
from vexa_meeting_api.events.webhooks.envelope import INTERNAL_DATA_KEYS
from doubles.places import MEETINGS, REPO

CONTRACT = REPO / "meetings/shared/contracts/bot-hot.v1"
SCHEMA = json.loads((CONTRACT / "bot-hot.schema.json").read_text())
KEY = Ed25519PrivateKey.generate()
ROOM = "abc-defg-hij"
SPAWN = dict(redis_url="r", token_secret="s", meeting_api_url="http://meeting-api:8080")


def conforms(instance, shape):
    Draft202012Validator({**SCHEMA, "$ref": f"#/$defs/{shape}"}).validate(instance)


def artifact(kind, c):
    return {"kind": kind, "sha256": c * 64, "api": 1, "key": f"bundles/{c * 64}.js", "signature": "c2ln", "key_id": "k"}


def doc(**over):
    d = {"schema": "bot-hot-rollout.v1", "rev": 4, "off": False,
         "artifacts": {"j2": artifact("join", "a"), "c2": artifact("capture", "b")},
         "default": {"join": "image", "capture": "image"}, "variants": [],
         "test_rooms": [{"platform": "google_meet", "native_meeting_id": ROOM}]}
    d.update(over)
    return d


def variant(name="v", percent=100, match=None, **run):
    return {"name": name, "percent": percent, "match": match or {"everyone": True}, **run}


def pick(d, *, user_id=1, platform="google_meet", native=ROOM, workspace=None, stopped=None):
    return choose(d, user_id=user_id, platform=platform, native_meeting_id=native, workspace_id=workspace,
                     stopped=stopped)


def sign(d, key=KEY, key_id="k"):
    payload = json.dumps(d)
    return json.dumps({"payload": payload, "key_id": key_id, "signature": base64.b64encode(
        key.sign(b"bot-hot-rollout.v1\n" + payload.encode())).decode()}).encode()


def bots(content, **kw):
    """HotBots over a dict source ``content``."""
    return HotBots(keys={"k": KEY.public_key()}, source=Source(content), **kw)


# ── bounds ────────────────────────────────────────────────────────────────────────────────────

def test_bounds_are_read_from_the_code_that_uses_them():
    bot = MEETINGS / "bot"
    assert BOUNDS == json.loads((bot / "modules/join/src/join-policy.bounds.json").read_text())
    assert SETTING_BOUNDS == json.loads((bot / "hot/settings.bounds.json").read_text())
    for table in (BOUNDS, SETTING_BOUNDS):
        for group, fields in table.items():
            for name, b in fields.items():
                assert _value_ok(b, b["default"]), f"{group}.{name}: its default is out of its own bounds"


@pytest.mark.parametrize("group", sorted(BOUNDS))
def test_every_join_number_is_accepted_up_to_its_bounds_and_refused_past_them(group):
    for name, b in BOUNDS[group].items():
        if b["type"] != "int":
            continue
        for value in (b["min"], b["default"], b["max"]):
            assert normalize({group: {name: value}}, BOUNDS, "x") == ({group: {name: value}}, []), name
        for value in (b["min"] - 1, b["max"] + 1):
            kept, problems = normalize({group: {name: value}}, BOUNDS, "x")
            assert kept == {} and len(problems) == 1 and name in problems[0]


@pytest.mark.parametrize("table, bad", [
    (BOUNDS, {"google_meet": {"maxKnocks": 0}}),
    (BOUNDS, {"google_meet": {"maxKnocks": True}}),
    (BOUNDS, {"google_meet": {"maxKnocks": 10, "reknockBackoffMs": [120000]}}),
    (BOUNDS, {"webex": {"x": 1}}),
    (BOUNDS, {"google_meet": 3}),
    (SETTING_BOUNDS, {"names": {"claimMinShare": 7}}),
    (SETTING_BOUNDS, {"names": {"claimMinShare": float("nan")}}),
    (SETTING_BOUNDS, {"transcription": {"maxBufferSec": "10"}}),
    (SETTING_BOUNDS, {"transcription": {"confidenceFilter": "loose"}}),
    (SETTING_BOUNDS, {"transcription": {"droppedPhrases": ["a"]}}),
    (SETTING_BOUNDS, {"transcription": {"droppedPhrases": ["thanks\x00you"]}}),
    (SETTING_BOUNDS, {"transcription": {"droppedPhrases": ["thanks \ud83d"]}}),
    (SETTING_BOUNDS, {"transcription": {"nope": 1}}),
])
def test_a_value_out_of_bounds_is_dropped_and_named(table, bad):
    kept, problems = normalize(bad, table, "x")
    assert len(problems) == 1 and "reknockBackoffMs" not in json.dumps(kept)


@pytest.mark.parametrize("group, wrong, right", [
    ("teams", {"sttRetryBaseMs": 60000, "sttRetryMaxMs": 5000}, {"sttRetryBaseMs": 5000, "sttRetryMaxMs": 5000}),
    ("teams", {"sttRetryBaseMs": 6000, "sttRetryMaxMs": 5500}, {"sttRetryMaxMs": 5000}),
    ("transcription", {"sttMinTimeoutMs": 60000, "sttTimeoutSec": 30}, {"sttMinTimeoutMs": 30000, "sttTimeoutSec": 30}),
    ("transcription", {"sttOverloadPauseBaseMs": 30000, "sttOverloadPauseMaxMs": 1000},
     {"sttOverloadPauseBaseMs": 1000, "sttOverloadPauseMaxMs": 1000}),
    ("transcription", {"quietVoiceRms": 0.005}, {"quietVoiceRms": 0.005, "silentSegmentRms": 0.005}),
    ("transcription", {"silentSegmentRms": 0.002}, {"quietVoiceRms": 0.004}),
])
def test_two_values_in_the_wrong_order_are_refused_and_not_reported_as_run(group, wrong, right):
    """The bot runs its image's values in place of such a pair."""
    def rollout_with(values):
        return doc(default={"join": "image", "capture": "image", "settings": {group: values}})
    with pytest.raises(ValueError, match="above"):
        usable(rollout_with(wrong))
    usable(rollout_with(right))
    ran = sanitize_report({"settings": {group: {**wrong}, "mixed": {"dropRms": 0.01}}, "problems": []})
    assert ran["settings"] == {"mixed": {"dropRms": 0.01}} and "above" in ran["problems"][0]
    assert sanitize_report({"settings": {group: right}})["settings"] == {group: right}


def test_a_floor_alone_is_held_to_no_timeout_the_deployment_may_have_raised():
    assert sanitize_report({"settings": {"transcription": {"sttMinTimeoutMs": 100000}}})["problems"] == []


@pytest.mark.parametrize("group, name", [
    *(("transcription", n) for n in ("sttMinTimeoutMs", "sttTimeoutPerAudioSec", "sttMinUploadBytesPerSec", "languageRecheckSec",
                                     "quietVoiceRms", "quietVoiceSec", "repeatLoopMin", "reconfirmLostWords",
                                     "sttBreakerThreshold", "sttOverloadPauseBaseMs", "sttOverloadPauseMaxMs")),
    *(("teams", n) for n in ("sttRetryBaseMs", "sttRetryMaxMs")),
    *(("mixed", n) for n in ("sttRetryBaseMs", "sttRetryMax", "jitsiHintCuts", "hintCutLagMs", "hintCutMinTurnMs", "missedOpenMs",
                             "firstTurnReachMs", "promptTailChars", "silencePromptResetMs", "minNewAudioMs", "repeatReachMs",
                             "tailDedupChars", "minLanguageProbability")),
    ("names", "fragmentMaxMs"), ("capture", "csrcInactiveMs"),
])
def test_a_rollout_may_carry_the_speech_and_capture_settings(group, name):
    b = SETTING_BOUNDS[group][name]
    good, bad = (b["values"], ["maybe"]) if b["type"] == "enum" else ([b["min"], b["max"]], [b["min"] - 1, b["max"] + 1, "1", True])
    # The other of an ordered pair, where the image's own value of it would leave no room.
    room = {"quietVoiceRms": {"silentSegmentRms": 0.05}, "sttOverloadPauseMaxMs": {"sttOverloadPauseBaseMs": 250}}.get(name, {})
    for value in good:
        d = doc(default={"join": "image", "capture": "image", "settings": {group: {name: value, **room}}})
        usable(d)
        assert resolve(d, None).settings == {group: {name: value, **room}} and not not_hot(resolve(d, None))
    for value in bad:
        assert normalize({group: {name: value}}, SETTING_BOUNDS, "x")[0] == {}


# ── choice ────────────────────────────────────────────────────────────────────────────────────

def test_the_default_is_the_image_with_nothing_changed():
    c = pick(doc())
    assert c.run.is_image and (c.run.name, c.reason, c.rollout_rev) == ("default", "default", 4)
    assert launch_document(c, lambda k: k) == {"schema": "bot-hot.v1"}


def test_test_rooms_people_workspaces_platforms_and_shares():
    d = doc(variants=[
        variant("room", match={"test_rooms": True}, join="j2"),
        variant("zoom", match={"everyone": True, "platforms": ["zoom"]}),
        variant("for7", match={"users": [7]}), variant("acme", match={"workspaces": ["ws"]}),
        variant("half", percent=50),
    ])
    assert (pick(d).run.name, pick(d).reason) == ("room", "test_room")
    assert pick(d, platform="zoom").run.name == "zoom"
    assert pick(d, user_id=7, native="x").reason == "user"
    assert pick(d, native="x", workspace="ws").reason == "workspace"
    picks = [pick(d, user_id=100 + u, native=f"m{u}").run.name for u in range(2000)]
    assert 0.45 < picks.count("half") / 2000 < 0.55 and set(picks) == {"half", "default"}
    assert picks[:50] == [pick(d, user_id=100 + u, native=f"m{u}").run.name for u in range(50)]


def test_a_variant_takes_what_it_does_not_name_from_the_default():
    d = doc(default={"join": "j2", "capture": "image", "settings": {"names": {"claimMinShare": 0.7}}},
            variants=[variant(capture="c2", join_policy={"teams": {"avModalTries": 4}})])
    r = pick(d).run
    assert (r.code["join"][0], r.code["capture"][0]) == ("j2", "c2")
    assert r.settings == {"names": {"claimMinShare": 0.7}} and r.join_policy == {"teams": {"avModalTries": 4}}


def test_an_unknown_or_wrong_kind_of_bundle_is_the_image():
    for name in ("gone", "c2"):
        r = pick(doc(variants=[variant(join=name)])).run
        assert r.code["join"] is None and name in r.problems[0]


def test_what_is_sent_and_recorded():
    c = pick(doc(variants=[variant(join="j2", capture="c2", settings={"names": {"claimMinShare": 0.7}},
                                   join_policy={"google_meet": {"maxKnocks": 3}})]))
    sent = launch_document(c, lambda k: f"https://s.example/{k}")
    conforms(sent, "Launch")
    assert sent["join"]["url"].endswith("a" * 64 + ".js") and sent["capture"]["version"] == "c2"
    rec = c.record()
    assert rec["join"] == {"version": "j2", "sha256": "a" * 64} and rec["fingerprint"] == c.run.fingerprint
    assert "s.example" not in json.dumps(rec)            # no signed URL in the database


def test_the_fingerprint_is_the_code_and_the_values():
    a, b = variant(join="j2"), variant(join="j2", settings={"names": {"claimMinShare": 0.7}})
    prints = {pick(doc(variants=[v])).run.fingerprint for v in (a, b, variant("w", join="j2"), variant(capture="c2"))}
    assert len(prints) == 4
    assert pick(doc(variants=[a])).run.fingerprint == pick(doc(rev=9, variants=[{**a, "percent": 100}])).run.fingerprint


def test_the_content_is_the_code_and_the_values_without_the_name_or_match():
    a = variant("a", match={"everyone": True}, join="j2", settings={"names": {"claimMinShare": 0.7}})
    b = variant("b", percent=5, match={"test_rooms": True, "platforms": ["teams"]}, join="j2",
                settings={"names": {"claimMinShare": 0.7}})
    ra, rb = resolve(doc(), a), resolve(doc(rev=9), b)
    assert ra.fingerprint != rb.fingerprint and ra.content == rb.content
    canonical = json.dumps({"bundles": {"capture": "image", "join": "a" * 64},
                            "values": {"join_policy": {}, "settings": {"names": {"claimMinShare": 0.7}},
                                       "settings_by_language": {}}}, sort_keys=True, separators=(",", ":"))
    assert ra.content == hashlib.sha256(canonical.encode()).hexdigest()
    others = [variant("a", join="j2"), variant("a", join="j2", capture="c2"),
              variant("a", join="j2", settings={"names": {"claimMinShare": 0.6}})]
    assert len({ra.content, *(resolve(doc(), v).content for v in others)}) == 4
    # a variant that names what the default already has is the default's content
    assert resolve(doc(default={"join": "j2"}), variant("c")).content == resolve(doc(default={"join": "j2"}), None).content
    assert pick(doc(variants=[a])).record()["content"] == ra.content


def test_stopped_content_is_refused_under_another_name_after_a_restart_too(capsys):
    """The stop is found from the launches of the content, under any name: a process that never saw the stop refuses the
    same content published again under a new name, falls back to the default, and logs the refusal once."""
    d = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    bad = resolve(d, d["variants"][0])
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    _seed(repo, bad.fingerprint, [True, False, False, False], content=bad.content)
    again = doc(rev=5, variants=[variant("renamed", percent=100, match={"test_rooms": True, "everyone": True}, join="j2")])
    assert resolve(again, again["variants"][0]).content == bad.content
    now = [0.0]
    h = bots({"rollout.json": sign(again)}, clock=lambda: now[0])
    for _ in range(3):
        choice, _sent = asyncio.run(h.launch(repo, **who))
        now[0] += 61
        assert choice.run.name == "default" and "test room" in choice.record()["stopped"]["renamed"]
    lines = [json.loads(x) for x in capsys.readouterr().out.splitlines() if "bot_hot_variant_refused" in x]
    assert len(lines) == 1 and lines[0]["fields"] == {
        "variant": "renamed", "content": bad.content, "why": choice.stopped["renamed"], "ran": "default", "rev": 5}
    # other content under the same new name runs
    other = doc(rev=6, variants=[variant("renamed", match={"test_rooms": True}, join="j2", capture="c2")])
    assert asyncio.run(bots({"rollout.json": sign(other)}).launch(repo, **who))[0].run.name == "renamed"


def test_going_back_to_an_earlier_revision_s_content_keeps_it_stopped():
    """Revision 4 runs content that is stopped; 5 takes it out; 6 puts the content of 4 back, as going back does. In the
    process that saw the stop, also when its launches are gone, and in a new process that reads them."""
    v4 = doc(rev=4, variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    bad = resolve(v4, v4["variants"][0])
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    _seed(repo, bad.fingerprint, [False] * 3, content=bad.content)
    now, b = [0.0], {"rollout.json": sign(v4)}
    h = bots(b, clock=lambda: now[0])
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "default"
    b["rollout.json"] = sign(doc(rev=5))
    now[0] += 61
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "default"
    back = {**v4, "rev": 6}
    b["rollout.json"] = sign(back)
    now[0] += 61
    assert asyncio.run(bots({"rollout.json": sign(back)}).launch(repo, **who))[0].run.name == "default"   # a new process
    repo._meetings.clear()
    choice = asyncio.run(h.launch(repo, **who))[0]
    assert (choice.rollout_rev, choice.run.name) == (6, "default") and "test room" in choice.stopped["bad"]


def test_an_earlier_revision_put_back_never_undoes_off():
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    now, b = [0.0], {"rollout.json": sign(doc(rev=4, variants=[variant(join="j2")]))}
    h = bots(b, clock=lambda: now[0])
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "v"
    b["rollout.json"] = sign(doc(rev=5, off=True))
    now[0] += ROLLOUT_TTL_S + 1
    assert asyncio.run(h.launch(repo, **who))[0].reason == "off"
    b["rollout.json"] = sign(doc(rev=4, variants=[variant(join="j2")]))     # the revision before "off", back in the source
    for _ in range(3):
        now[0] += ROLLOUT_TTL_S + 1
        choice, sent = asyncio.run(h.launch(repo, **who))
        assert (choice.reason, choice.rollout_rev, sent) == ("off", 5, None)


def test_off_reaches_new_launches_well_within_30_s():
    """The rollout is read every ROLLOUT_TTL_S; a failed read is tried again ROLLOUT_RETRY_S after it ended. Worst case: a
    read that began just before "off" was published, the wait, the next read, and one failed read in between."""
    worst = signed_hot.DEADLINE_S + ROLLOUT_TTL_S + signed_hot.DEADLINE_S + signed_hot.DEADLINE_S + ROLLOUT_RETRY_S
    assert worst <= 25
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    now, b = [0.0], {"rollout.json": sign(doc(rev=4, variants=[variant(join="j2")]))}
    h = bots(b, clock=lambda: now[0])
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "v"
    b["rollout.json"] = sign(doc(rev=5, off=True))
    now[0] += ROLLOUT_TTL_S - 1
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "v"                       # not yet read
    now[0] += 1
    assert asyncio.run(h.launch(repo, **who))[0].reason == "off"
    # a failed read keeps the last good rollout and does not hold "off" back past one retry
    b["rollout.json"] = sign(doc(rev=6, variants=[variant(join="j2")]))
    now[0] += ROLLOUT_TTL_S
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "v"
    b["rollout.json"] = OSError("down")
    now[0] += ROLLOUT_TTL_S
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "v"                       # last good on error
    b["rollout.json"] = sign(doc(rev=7, off=True))
    now[0] += ROLLOUT_RETRY_S
    assert asyncio.run(h.launch(repo, **who))[0].reason == "off"


def test_each_refused_rollout_is_logged_once(capsys):
    now, b = [0.0], {"rollout.json": sign(doc(rev=4))}
    h = bots(b, clock=lambda: now[0])
    asyncio.run(h.rollout())
    refused = [doc(rev=5, variants=[variant("x", join="nope")]), doc(rev=6, variants=[variant("y", join="nope")])]
    for d in (*refused, refused[0], refused[1]):
        b["rollout.json"] = sign(d)
        now[0] += ROLLOUT_TTL_S + 1
        assert asyncio.run(h.rollout())["rev"] == 4
    lines = [json.loads(x)["fields"] for x in capsys.readouterr().out.splitlines() if '"bot_hot_rollout_refused"' in x]
    assert [x["rev"] for x in lines] == [5, 6] and len({x["sha256"] for x in lines}) == 2


# ── the store ────────────────────────────────────────────────────────────────────────────────

def test_the_contracts_own_example_is_chosen_from():
    d = json.loads((CONTRACT / "golden/Rollout.canary.json").read_text())
    conforms(d, "Rollout")
    for v in d["variants"]:
        assert not resolve(d, v).problems


def test_a_rollout_is_read_once_per_ttl_and_only_when_signed():
    now = [0.0]
    b = {"rollout.json": sign(doc())}
    h = bots(b, clock=lambda: now[0])
    run = asyncio.run

    assert run(h.rollout())["rev"] == 4 and run(h.rollout())["rev"] == 4 and len(b["reads"]) == 1
    tampered = json.loads(sign(doc(rev=5)))
    tampered["payload"] = tampered["payload"].replace('"rev": 5', '"rev": 6')
    for bad in (OSError("down"), b"not json", json.dumps(tampered).encode(), sign(doc(rev=5), Ed25519PrivateKey.generate()),
                sign(doc(rev=5), key_id="other"), sign({"schema": "other", "rev": 5}), sign(doc(rev=3)), None,
                b" " * (signed_hot.MAX_BYTES + 1)):
        b["rollout.json"] = bad
        now[0] += 31
        n = len(b["reads"])
        assert run(h.rollout())["rev"] == 4, bad
        assert run(h.rollout())["rev"] == 4 and len(b["reads"]) == n + 1     # not a read per launch
    b["rollout.json"] = sign(doc(rev=5))
    now[0] += signed_hot.RETRY_S + 1
    assert run(h.rollout())["rev"] == 5


def test_no_rollout_no_trusted_key_or_an_old_one_runs_the_image():
    repo = InMemoryMeetingRepo()
    who = dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    assert asyncio.run(bots({}).launch(repo, **who)) is None
    assert asyncio.run(HotBots(source=Source({"rollout.json": sign(doc())})).launch(repo, **who)) is None
    off, sent = asyncio.run(bots({"rollout.json": sign(doc(off=True))}).launch(repo, **who))
    assert sent is None and off.run.is_image and off.reason == "off"
    # a restart forgets nothing: the newest revision a launch was made by is in the database
    asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="x",
                                    data={"bot_hot_used": {"rev": 5, "sha256": None}}))
    assert asyncio.run(bots({"rollout.json": sign(doc(rev=4))}).launch(repo, **who)) is None
    assert asyncio.run(bots({"rollout.json": sign(doc(rev=5))}).launch(repo, **who)) is not None


def test_off_is_remembered_by_the_launches_made_under_it():
    repo = InMemoryMeetingRepo()
    who = dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    choice, _ = asyncio.run(bots({"rollout.json": sign(doc(rev=8, off=True))}).launch(repo, **who))
    asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="x", data={"bot_hot_used": choice.used()}))
    # a restarted meeting-api, and the revision from before "off" put back in the source
    assert asyncio.run(bots({"rollout.json": sign(doc(rev=7))}).launch(repo, **who)) is None



def test_another_rollout_under_a_used_revision_is_refused_after_a_restart_too():
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    used = {"rollout.json": sign(doc(rev=8, off=True))}
    choice, _ = asyncio.run(bots(used).launch(repo, **who))
    assert len(choice.rollout_sha256) == 64
    asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="x", data={"bot_hot_used": choice.used()}))
    assert asyncio.run(bots({"rollout.json": sign(doc(rev=8))}).launch(repo, **who)) is None
    again, _ = asyncio.run(bots(used).launch(repo, **who))
    assert again.reason == "off" and {**again.record(), "launched": 0} == {**choice.record(), "launched": 0}
    chosen, sent = asyncio.run(bots({"rollout.json": sign(doc(rev=9))}).launch(repo, **who))
    assert sent and chosen.rollout_sha256 and chosen.rollout_sha256 != choice.rollout_sha256


def test_a_meeting_s_newest_rollout_only_rises():
    at = lambda rev, sha="a": Choice(IMAGE_RUN, "default", rev, rollout_sha256=sha).used()
    ten = {"rev": 10, "sha256": "a"}
    assert newer_used(None, at(10)) == newer_used({"rev": 8, "sha256": "b"}, at(10)) == newer_used({"rev": 10, "sha256": None}, at(10)) == ten
    assert newer_used(ten, at(8)) == newer_used(ten, at(10, "c")) == newer_used({"rev": "11"}, ten) == ten
    assert merge_data({"bot_hot_used": ten, "a": 1, "b": 2}, {"bot_hot_used": at(8), "a": None}) == {"bot_hot_used": ten, "b": 2}
    assert merge_data({"bot_hot_used": ten}, {"b": 2}) == {"bot_hot_used": ten, "b": 2}        # a launch with hot bots off


def test_a_launch_on_an_older_rollout_does_not_lower_what_a_restart_remembers(monkeypatch):
    """Two meeting-api processes, one still on revision 8, and a room launched again by it."""
    async def go():
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        async def spawn(rev):
            monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(doc(rev=rev))}))
            m = await request_bot(repo, runtime, user_id=1, platform="google_meet", native_meeting_id=ROOM,
                                  continue_meeting=True, **SPAWN)
            row = next(iter(repo._meetings.values()))
            row["status"] = "completed"
            return row["data"]
        assert (await spawn(10))["bot_hot_used"]["rev"] == 10
        # the one on 8 read the source before 10 was there
        old = bots({"rollout.json": sign(doc(rev=8))})
        old._repo = None
        assert (await old.rollout())["rev"] == 8
        monkeypatch.setattr(deployment, "_default", old)
        await request_bot(repo, runtime, user_id=1, platform="google_meet", native_meeting_id=ROOM, continue_meeting=True, **SPAWN)
        data = next(iter(repo._meetings.values()))["data"]
        assert len(repo._meetings) == 1 and data["bot_hot"]["rollout_rev"] == 8 and data["bot_hot_used"]["rev"] == 10
        assert await bots({"rollout.json": sign(doc(rev=9))}).rollout(repo) is None
        assert (await bots({"rollout.json": sign(doc(rev=10))}).rollout(repo))["rev"] == 10
    asyncio.run(go())


@pytest.mark.parametrize("percent", [-1, 101, True, 50.5, None, "50"])
def test_a_percent_outside_0_to_100_refuses_the_rollout(percent):
    d = doc(variants=[variant(percent=percent)])
    assert asyncio.run(bots({"rollout.json": sign(d)}).rollout(InMemoryMeetingRepo())) is None


def test_every_number_has_both_bounds():
    """``1e999`` is valid JSON and is read as infinity."""
    inf = json.loads("1e999")
    for table in (BOUNDS, SETTING_BOUNDS):
        for group, fields in table.items():
            for name, b in fields.items():
                if b["type"] in ("int", "number"):
                    assert b["min"] <= b["default"] <= b["max"] or b["default"] == b.get("off"), (group, name)
                    given = [inf, -inf, b["max"] + 1, b["min"] - 1, 10**400]
                elif b["type"] == "int_list":
                    given = [[inf], [-1], [b["each_max"] + 1], [0] * 21]
                else:
                    continue
                for v in given:
                    assert normalize({group: {name: v}}, table, "x")[0] == {}, (group, name, v)
    d = json.dumps(doc(variants=[variant()])).replace('"percent": 100', '"percent": 1e999')
    with pytest.raises(ValueError):
        usable(json.loads(d))


def test_a_configuration_too_large_for_the_environment_is_not_sent():
    phrases = lambda n: doc(default={"join": "image", "capture": "image", "settings": {"transcription": {"droppedPhrases": [f"{i:03d}" + "ж" * 190 for i in range(n)]}}})
    who = dict(user_id=1, platform="google_meet", native_meeting_id="m")
    choice, sent = asyncio.run(bots({"rollout.json": sign(phrases(10))}).launch(InMemoryMeetingRepo(), **who))
    assert "ж" in sent and choice.reason == "default"
    assert asyncio.run(bots({"rollout.json": sign(phrases(200))}).launch(InMemoryMeetingRepo(), **who)) is None      # refused whole


def test_a_report_holds_only_what_the_database_can_store():
    got = sanitize_report({"settings": {}, "problems": ["a\x00b", "\ud800"], "join": {
        "source": "image", "version": "v\x00", "load_ms": float("nan"), "requested": {"version": "j\x00"}}})
    assert got["problems"] == ["ab", "?"] and got["join"] == {"source": "image", "version": "v", "requested": {"version": "j"}}
    json.dumps(got, allow_nan=False).encode()


def test_a_receiver_is_never_told_which_variant_a_bot_was():
    from types import SimpleNamespace

    from vexa_meeting_api.bots.lifecycle.status_webhook import _minimal_meeting_projection
    rec = SimpleNamespace(connection_id="c", status=None, completion_reason=None, failure_stage=None,
                          data={"bot_hot": {}, "bot_hot_ran": {"settings": {}}, "transcript_gaps": [], "kept": 1})
    assert _minimal_meeting_projection(SimpleNamespace(record=rec))["data"] == {"kept": 1}
    # with the database unreadable, the record's data leaves stripped exactly as a delivered payload is
    every = {k: 1 for k in INTERNAL_DATA_KEYS}
    rec.data = {**every, "kept": 1}
    assert _minimal_meeting_projection(SimpleNamespace(record=rec))["data"] == {"kept": 1}


def test_trusted_keys_come_only_from_a_readable_list():
    pem = KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode()
    assert list(signed_hot.trusted_keys(json.dumps([{"id": "k", "ed25519_public_pem": pem}]), name="VEXA_BOT_HOT_KEYS")) == ["k"]
    for bad in (None, "", "x", "{}", json.dumps([{"id": "k", "ed25519_public_pem": "nope"}])):
        assert signed_hot.trusted_keys(bad, name="VEXA_BOT_HOT_KEYS") == {}


# ── the automatic stop ───────────────────────────────────────────────────────────────────────

T0 = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)


def launches(outcomes, *, reason="everyone", platform="google_meet", room=None, join="j2", source="bundle", users=3):
    """Newest first, as the repo answers; ``outcomes`` oldest first: True joined, False did not."""
    return [{"launched_at": T0 + timedelta(minutes=i), "user_id": i % users, "platform": platform, "native_meeting_id": room or f"m{i}",
             "status": "completed" if ok else "failed", "stop_requested": None,
             "reason": None if ok else "awaiting_admission_timeout", "active": ok,
             "chosen": {"reason": reason, "join": {"version": join}}, "ran": {"join": {"source": source}, "joined": ok}}
            for i, ok in enumerate(outcomes)][::-1]


def test_a_join_dated_ahead_of_the_clock_does_not_hold_off_the_stop(monkeypatch):
    """A process whose clock runs a day fast launches one bot that joins; 20 meetings of 4 accounts fail after it."""
    now = datetime.now(timezone.utc)

    def row(n, *, at, ok):
        return {"user_id": n % 4, "platform": "google_meet", "native_meeting_id": f"m{n}", "status": "completed" if ok else "failed",
                "data": {"bot_hot": {"fingerprint": "f", "reason": "everyone", "launched": int(at.timestamp()), "join": {"version": "j2"}},
                         "bot_hot_ran": {"join": {"source": "bundle"}, **({"joined": True} if ok else {})}}}

    rows = [row(n, at=now - timedelta(minutes=30 - n), ok=False) for n in range(20)] + [row(99, at=now + timedelta(days=1), ok=True)]
    said = []
    monkeypatch.setattr(kept_launches, "log_event", lambda event, **kw: said.append((event, kw["fields"])))
    got = kept_launches.hot_launches(rows, "f", limit=400)
    assert len(got) == 20 and "meetings in a row were not joined" in autostop.verdict(got, [])
    assert [(e, f["left_out"]) for e, f in said] == [("bot_hot_launch_ahead_of_clock", 1)] and 86_000 < said[0][1]["ahead_s"] <= 86_400
    soon = [row(99, at=now + kept_launches.HOT_LAUNCH_AHEAD / 2, ok=True)]                    # a clock a little ahead is still read
    assert len(kept_launches.hot_launches(soon, "f", limit=9)) == 1 and len(said) == 1


def test_a_look_that_hangs_as_it_is_cancelled_holds_no_launch_past_its_time(monkeypatch):
    """A database session on a silent connection: the read never answers, and its cleanup takes long too."""
    import time

    monkeypatch.setattr(verdict_watch, "AUTOSTOP_TIMEOUT_S", 0.05)
    d, who = doc(variants=[variant(join="j2")]), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)

    class Silent(InMemoryMeetingRepo):
        async def bot_hot_launches(self, *a, **k):
            try:
                await asyncio.sleep(30)
            finally:
                await asyncio.shield(asyncio.sleep(1.0))                              # the cleanup of the cancelled read

    async def go():
        h = bots({"rollout.json": sign(d)})
        began = time.monotonic()
        choice = (await h.launch(Silent(), **who))[0]
        assert choice.reason == "stops_unknown" and time.monotonic() - began < 0.5
        assert len(h._watch._deadline.left) == 1
        await asyncio.sleep(1.1)
        assert not h._watch._deadline.left                                                             # it ended by itself
    asyncio.run(go())


def test_three_failures_in_a_row_in_a_test_room():
    assert autostop.verdict(launches([True, False, False], reason="test_room", room=ROOM), []) is None
    assert "test room" in autostop.verdict(launches([True, False, False, False], reason="test_room", room=ROOM), [])
    assert autostop.verdict(launches([False, False, False, True], reason="test_room", room=ROOM), []) is None


def test_fifteen_meetings_in_a_row_but_not_one_meeting_fifteen_times():
    assert autostop.verdict(launches([False] * 15), [])
    assert autostop.verdict(launches([False] * 30, room="one-room"), []) is None


def test_one_account_never_stops_a_variant_for_the_others():
    assert autostop.verdict(launches([False] * 15, users=3), []) and not autostop.accounts(launches([False] * 15, users=3))
    assert autostop.verdict(launches([False] * 60, users=2), []) is None
    alone = launches([False] * 60, users=1)
    assert autostop.verdict(alone, []) is None and list(autostop.accounts(alone)) == [0]
    assert autostop.accounts(launches([False] * 14, users=1)) == {}
    last = alone[0]["launched_at"]                                                         # a week later it meets the variant again
    assert autostop.accounts(alone, last + timedelta(days=6, hours=23)) and autostop.accounts(alone, last + timedelta(days=7)) == {}
    again = {**alone[0], "launched_at": last + timedelta(days=8), "native_meeting_id": "again"}
    assert list(autostop.accounts([again, *alone], last + timedelta(days=9))) == [0]
    assert autostop.accounts(launches([False] * 14 + [True], users=1)) == {}
    assert autostop.accounts(launches([False] * 60, users=1, room="one-room")) == {}
    # another account's join ends the row of all, not the account's own
    joined = {**launches([True], users=1)[0], "user_id": 7}
    assert autostop.verdict([joined, *launches([False] * 15)], []) is None
    assert list(autostop.accounts([joined, *alone])) == [0]


def test_one_platform_that_fails_is_said_before_anything_stops():
    teams = launches([False] * 8, platform="teams", users=1)
    meet = [{**r, "native_meeting_id": f"g{i}"} for i, r in enumerate(launches([True] * 8))]
    rows = [r for pair in zip(teams, meet) for r in pair]
    assert autostop.verdict(rows, []) is None and autostop.accounts(rows) == {}
    assert autostop.failing(rows) == {"teams": "8 meetings in a row were not joined, of 1 account(s): 8 awaiting_admission_timeout"}
    assert autostop.failing(rows[2:]) == {}


def test_a_clearly_worse_share_stops_and_luck_does_not():
    half, third = [True, False] * 50, [True, False, False] * 33
    assert "against" in autostop.verdict(launches(third + [True], users=7), launches([True, True, False] * 33, users=7))
    assert autostop.verdict(launches(half), launches(half)) is None
    assert autostop.verdict(launches(half[:38]), launches([True] * 100)) is None             # too few
    assert autostop.verdict(launches([True, True, False] * 20), launches([True] * 3)) is None  # no default to compare
    assert autostop.verdict(launches(half, reason="test_room"), launches([True] * 100)) is None
    assert autostop.verdict(launches(half), launches([True] * 100, platform="zoom")) is None


def test_launches_that_say_nothing_about_the_variant_are_not_counted():
    assert autostop.verdict(launches([False] * 20, source="image"), []) is None               # fell back to the image
    rows = launches([False] * 20)
    assert autostop.verdict([{**r, "stop_requested": True} for r in rows], []) is None
    assert autostop.verdict([{**r, "status": "joining"} for r in rows], []) is None


def _seed(repo, fingerprint, outcomes, reason="test_room", user_id=1, room=None, at=T0, content=None):
    epoch = int(at.replace(tzinfo=timezone.utc).timestamp())
    for i, ok in enumerate(outcomes):
        row = asyncio.run(repo.create_meeting(
            user_id=user_id, platform="google_meet", native_meeting_id=f"{room}{i}" if room else ROOM, data={
                "bot_hot": {"fingerprint": fingerprint, "reason": reason, "rollout_rev": 4, "launched": epoch + i, "join": {"version": "j2"},
                            **({"content": content} if content else {})},
                "bot_hot_ran": {"join": {"source": "bundle"}, **({"joined": True} if ok else {})}}))
        repo._meetings[row["id"]].update(status="completed" if ok else "failed")


def test_a_stopped_variant_is_passed_over_and_said_once(capsys):
    d = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    _seed(repo, resolve(d, d["variants"][0]).fingerprint, [True, False, False, False])
    now, b = [0.0], {"rollout.json": sign(d)}
    h = bots(b, clock=lambda: now[0])
    for _ in range(3):
        choice, _sent = asyncio.run(h.launch(repo, **who))
        now[0] += 61
        assert choice.run.name == "default" and "test room" in choice.record()["stopped"]["bad"]
    assert capsys.readouterr().out.count("bot_hot_variant_stopped") == 1
    # the same bundle under another name, in this process: its content is held
    b["rollout.json"] = sign(doc(rev=5, variants=[variant("bad-2", match={"test_rooms": True}, join="j2")]))
    repo._meetings.clear()
    choice = asyncio.run(h.launch(repo, **who))[0]
    assert choice.run.name == "default" and "test room" in choice.stopped["bad-2"]


def test_an_account_whose_own_meetings_fail_is_passed_over_alone(capsys):
    d = doc(variants=[variant(join="j2")])
    fingerprint = resolve(d, d["variants"][0]).fingerprint
    repo, now = InMemoryMeetingRepo(), [0.0]
    h = bots({"rollout.json": sign(d)}, clock=lambda: now[0])
    _seed(repo, fingerprint, [False] * 20, reason="everyone", user_id=5, room="a")

    def choice(user_id):
        now[0] += 61
        return asyncio.run(h.launch(repo, user_id=user_id, platform="google_meet", native_meeting_id="m"))[0]

    for _ in range(2):
        mine = choice(5)
        assert mine.run.name == "default" and "this account" in mine.record()["stopped"]["v"]
        assert choice(6).run.name == "v" and not choice(6).stopped
    out = capsys.readouterr().out
    assert out.count("bot_hot_account_stopped") == 1 and out.count("bot_hot_failing") == 1 and "bot_hot_variant_stopped" not in out
    _seed(repo, fingerprint, [False] * 5, reason="everyone", user_id=6, room="b", at=T0 + timedelta(minutes=1))
    assert choice(7).run.name == "v"
    _seed(repo, fingerprint, [False] * 5, reason="everyone", user_id=8, room="c", at=T0 + timedelta(minutes=2))
    assert choice(7).run.name == "default" and choice(5).run.name == "default"


def test_an_account_passed_over_does_not_flatter_the_variant():
    d = doc(default={"join": "j1"}, variants=[variant(join="j2")])
    default, v = resolve(d, None), resolve(d, d["variants"][0])
    # the variant joins half, the default three quarters; one account, passed over, goes on failing on the default
    theirs = [{**r, "user_id": 9, "chosen": {**r["chosen"], "stopped": {"v": "why"}}}
              for r in launches([False] * 60, join="j1", reason="default")]
    rows = {v.content: launches([False, True] * 60),
            default.content: theirs + launches([True, True, True, False] * 30, join="j1", reason="default")}

    class Repo:
        async def bot_hot_launches(self, fingerprint, *, content, **_window):
            return rows[content]

    assert "against the default's 75% of 120" in asyncio.run(autostop.stopped(Repo(), [v], default)).everyone[v.content]



def test_one_account_with_many_launches_does_not_carry_the_share():
    of = lambda user, rows: [{**r, "user_id": user} for r in rows]
    others = [r for u in range(1, 7) for r in of(u, launches([True] * 10))]
    default = [r for u in range(1, 8) for r in of(u, launches([True] * 10, join="j1", reason="default"))]
    heavy = [r for pair in zip(of(7, launches([False] * 14)), others) for r in pair] + others[14:]
    assert _worse([autostop.outcome(r) for r in heavy], [autostop.outcome(r) for r in default])
    assert autostop.verdict(heavy, default) is None
    # the same failures of two accounts more: it holds without any one of them
    spread = [{**r, "user_id": 7 + n % 3} if not autostop.outcome(r) else r for n, r in enumerate(heavy)]
    assert "joined 81% of 74" in autostop.verdict(spread, default)


def test_a_default_that_fails_everywhere_gives_way_to_the_image():
    d = doc(default={"join": "j2", "capture": "image"})
    r = resolve(d, None)
    c = pick(d, stopped={r.content: "why"})
    assert c.run.is_image and c.run.name == "image" and c.stopped == {"default": "why"}


class Launches(InMemoryMeetingRepo):
    """The launches as a database that takes time gives them."""
    def __init__(self):
        super().__init__()
        self.looks, self.down, self.wait = 0, False, 0.02

    async def bot_hot_launches(self, *a, **k):
        self.looks += 1
        await asyncio.sleep(self.wait)
        if self.down:
            raise RuntimeError("db")
        return await super().bot_hot_launches(*a, **k)


def test_the_verdict_on_one_rollout_does_not_serve_the_next():
    """A good look at revision 4, then revision 5, whose first look fails: its variants go out with their stop
    unknown otherwise, so the launch runs the image until a look at 5 answers."""
    who = dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)

    async def go():
        repo, now = Launches(), [0.0]
        content = {"rollout.json": sign(doc(rev=4, variants=[variant(join="j2")]))}
        h = bots(content, clock=lambda: now[0])
        assert (await h.launch(repo, **who))[0].run.name == "v" and repo.looks == 1
        content["rollout.json"] = sign(doc(rev=5, variants=[variant("w", join="j2")]))
        repo.down = True
        now[0] += signed_hot.TTL_S + 1                                       # the verdict on 4 is still good for 4
        choice = (await h.launch(repo, **who))[0]
        assert (choice.rollout_rev, choice.reason, choice.run.is_image) == (5, "stops_unknown", True) and repo.looks == 2
        repo.down = False
        now[0] += AUTOSTOP_RETRY_S
        assert (await h.launch(repo, **who))[0].run.name == "w"
    asyncio.run(go())


def test_no_launch_gets_a_variant_before_the_stop_is_known():
    d, who = doc(variants=[variant(join="j2")]), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    fingerprint = resolve(d, d["variants"][0]).fingerprint

    async def go():
        repo, now = Launches(), [0.0]
        repo.down = True
        h = bots({"rollout.json": sign(d)}, clock=lambda: now[0])
        many = await asyncio.gather(*(h.launch(repo, **who) for _ in range(10)))
        assert {(c.reason, c.run.is_image, sent) for c, sent in many} == {("stops_unknown", True, None)} and repo.looks == 1
        assert (await h.launch(repo, **who))[0].reason == "stops_unknown" and repo.looks == 1       # not a look per launch
        repo.down = False
        now[0] += AUTOSTOP_RETRY_S
        many = await asyncio.gather(*(h.launch(repo, **who) for _ in range(10)))
        assert {c.run.name for c, _ in many} == {"v"} and repo.looks == 2
        repo.down = True                                                                         # known: a failed look keeps it
        now[0] += AUTOSTOP_TTL_S
        assert (await h.launch(repo, **who))[0].run.name == "v" and repo.looks == 3
        now[0] += VERDICT_GOOD_FOR_S                                                       # but not for ever
        assert (await h.launch(repo, **who))[0].reason == "stops_unknown"
        repo.down = False
        now[0] += AUTOSTOP_RETRY_S
        assert (await h.launch(repo, **who))[0].run.name == "v"
    asyncio.run(go())

    repo = Launches()
    _seed(repo, fingerprint, [True, False, False, False])

    async def stopped_at_once():
        return await asyncio.gather(*(h.launch(repo, **who) for h in [bots({"rollout.json": sign(d)})] for _ in range(10)))
    assert {c.run.name for c, _ in asyncio.run(stopped_at_once())} == {"default"}


def test_a_launch_that_goes_away_does_not_end_the_look_for_the_others():
    async def go():
        d, who = doc(variants=[variant(join="j2")]), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
        repo, h = Launches(), bots({"rollout.json": sign(d)})
        first, second = (asyncio.create_task(h.launch(repo, **who)) for _ in range(2))
        while not repo.looks:
            await asyncio.sleep(0.001)
        first.cancel()
        assert (await second)[0].run.name == "v" and repo.looks == 1 and first.cancelled()
    asyncio.run(go())


def _with(path, value):
    d = doc(default={"join": "j2", "capture": "c2"}, variants=[variant(join="j2")])
    at = d
    for k in path[:-1]:
        at = at[k]
    if value is KeyError:
        del at[path[-1]]
    else:
        at[path[-1]] = value
    return d


@pytest.mark.parametrize("path,value", [
    (("artifacts", "j2", "key_id"), KeyError), (("artifacts", "j2", "sha256"), KeyError), (("artifacts", "j2", "key"), KeyError),
    (("variants", 0, "match"), []), (("variants", 0, "match"), {"users": 5}), (("variants", 0, "match"), {"everyone": "yes"}),
    (("default",), []), (("artifacts",), []), (("test_rooms",), ["a"]), (("variants", 0, "join"), {}), (("variants",), None),
    (("variants", 0, "join"), "j9"), (("variants", 0, "join"), "c2"), (("default", "settings"), {"nope": {"a": 1}}),
    (("variants",), [variant(), variant()]), (("variants", 0, "name"), "default"), (("off",), "true"), (("unknown",), 1)])
def test_a_rollout_not_every_launch_can_be_made_from_leaves_the_last_good_one(path, value, capsys):
    now, b = [0.0], {"rollout.json": sign(_with(("note",), "good"))}
    h, repo = bots(b, clock=lambda: now[0]), InMemoryMeetingRepo()
    who = dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    assert asyncio.run(h.launch(repo, **who))[1]
    b["rollout.json"] = sign({**_with(path, value), "rev": 5})
    now[0] += 31
    choice, sent = asyncio.run(h.launch(repo, **who))
    assert sent and choice.rollout_rev == 4 and '"bot_hot_rollout_refused"' in capsys.readouterr().out


def test_off_is_taken_whatever_else_the_rollout_says():
    d = {**_with(("variants", 0, "match"), []), "off": True}
    assert asyncio.run(bots({"rollout.json": sign(d)}).rollout(InMemoryMeetingRepo()))["off"] is True


def test_a_rollout_is_written_to_the_rows_of_a_few_accounts(monkeypatch):
    """A starting process reads every row that has it, so not every launch may add one; one row alone could be deleted."""
    now, b, rooms = [0.0], {"rollout.json": sign(doc(rev=9))}, iter(range(100))
    monkeypatch.setattr(deployment, "_default", bots(b, clock=lambda: now[0]))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()

    def used(*users):
        ids = [spawn(repo, runtime, user_id=u, native_meeting_id=f"aaa-aaaa-{next(rooms):03d}")["id"] for u in users]
        return [repo._meetings[i]["data"].get("bot_hot_used", {}).get("rev") for i in ids]

    assert used(1, 1, 2, 3, 4, 5, 6, 1) == [9, None, 9, 9, 9, 9, None, None]
    b["rollout.json"] = sign(doc(rev=10))                           # the next launch on a new one writes it, whenever that is
    now[0] += 31
    assert used(1, 1, 6) == [10, None, 10]
    for i in [i for i, m in repo._meetings.items() if m["user_id"] == 1]:
        del repo._meetings[i]                                       # the account is deleted
    assert asyncio.run(bots({"rollout.json": sign(doc(rev=9))}).rollout(repo)) is None
    now[0] += REMEMBER_AGAIN_S
    assert used(2, 3, 4) == [10, 10, 10] and used(5, 6, 2) == [None, None, None]
    now[0] += REMEMBER_AGAIN_S
    assert used(9, 9, 7) == [10, None, None]                        # enough accounts have it: one row an hour
    b["rollout.json"] = sign(doc(rev=11))                           # twice in one day
    now[0] += 31
    assert used(9) == [11]


def test_a_launch_whose_row_is_not_stored_does_not_count_as_written(monkeypatch):
    class Failing(InMemoryMeetingRepo):
        down = True

        async def create_meeting_guarded(self, **kw):
            if self.down:
                raise RuntimeError("db")
            return await super().create_meeting_guarded(**kw)

    monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(doc())}))
    repo, runtime = Failing(), FakeRuntimeClient()
    with pytest.raises(RuntimeError):
        spawn(repo, runtime)
    repo.down = False
    assert repo._meetings[spawn(repo, runtime)["id"]]["data"]["bot_hot_used"]["rev"] == 4


def _run_ends(repo, meeting_id, session_uid, *events):
    """One bot's lifecycle over the row, as the callback writes it."""
    sink, row = LifecycleSink(), repo._meetings[meeting_id]
    for status in events:
        sink.store.rehydrate(session_uid, row["status"], row["data"])
        rec = sink.apply({"connection_id": session_uid, "status": status, "bot_hot": {
            "settings": {}, "problems": [], "join": {"source": "bundle", "version": "j2"}}})
        asyncio.run(repo.merge_meeting_data(meeting_id, rec.data))
        row["status"] = rec.status.value


def test_a_continued_meeting_is_judged_by_each_launch_and_not_by_the_run_before(monkeypatch):
    """The row keeps the trail of the run that joined; three launches after it fail, in a test room, on that one row."""
    d = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    now = [0.0]
    monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(d)}, clock=lambda: now[0]))
    repo, runtime, fingerprint = InMemoryMeetingRepo(), FakeRuntimeClient(), resolve(d, d["variants"][0]).fingerprint
    variants = []
    for n, events in enumerate([("joining", "active", "completed")] + [("joining", "failed")] * 4):
        now[0] += 61
        m = spawn(repo, runtime, continue_meeting=True)
        row = repo._meetings[m["id"]]
        row["data"]["bot_hot"]["launched"] += n                                                  # the runs are not in one second
        variants.append(row["data"]["bot_hot"]["variant"])
        _run_ends(repo, m["id"], f"s{n}", *events)
    assert len(repo._meetings) == 1 and variants == ["bad"] * 4 + ["default"]
    data = row["data"]
    assert any(t["to"] == "active" for t in data["status_transition"])                           # the run before it, still there
    rows = asyncio.run(repo.bot_hot_launches(fingerprint, limit=9))
    assert [autostop.outcome(r) for r in rows] == [False, False, False, True]
    assert len(json.dumps(data["bot_hot_before"])) < 3000


def test_a_meeting_made_a_plan_again_is_judged_by_each_launch_that_claims_it(monkeypatch):
    """PUT …/intent turns the ended meeting back into a plan, and the next launch claims that row: the run that joined
    stays in the trail, and the launches after it that fail count as failed, so the stop comes as on a new row."""
    d = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    now = [0.0]
    monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(d)}, clock=lambda: now[0]))
    repo, runtime, fingerprint = InMemoryMeetingRepo(), FakeRuntimeClient(), resolve(d, d["variants"][0]).fingerprint
    variants, row = [], None
    for n, events in enumerate([("joining", "active", "completed")] + [("joining", "failed")] * 4):
        now[0] += 61
        if row:
            row["status"] = "idle"                                                               # what set_intent writes
        m = spawn(repo, runtime)
        row = repo._meetings[m["id"]]
        assert "bot_hot_ran" not in row["data"] and "completion_reason" not in row["data"]
        row["data"]["bot_hot"]["launched"] += n
        variants.append(row["data"]["bot_hot"]["variant"])
        _run_ends(repo, m["id"], f"s{n}", *events)
    assert len(repo._meetings) == 1 and variants == ["bad"] * 4 + ["default"]
    rows = asyncio.run(repo.bot_hot_launches(fingerprint, limit=9))
    assert [autostop.outcome(r) for r in rows] == [False, False, False, True]


def test_a_launch_on_a_reused_row_that_hangs_in_a_test_room_counts_as_failed(monkeypatch):
    """The run before was in the meeting; this launch's bundle hangs and reports nothing. Its own part of the trail
    has no `active`, so it is a failure in a test room, on a continued meeting and on a claimed plan alike."""
    d = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")])
    monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(d)}))
    fingerprint = resolve(d, d["variants"][0]).fingerprint
    for path in ("continue", "claim"):
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        m = spawn(repo, runtime)
        _run_ends(repo, m["id"], "s0", "joining", "active", "completed")
        row = repo._meetings[m["id"]]
        if path == "claim":
            row["status"] = "idle"
            spawn(repo, runtime)
        else:
            spawn(repo, runtime, continue_meeting=True)
        assert row["data"]["bot_hot"]["trail_from"] == 3, path
        row["data"]["status_transition"].append({"from": "requested", "to": "failed"})   # the runtime's end of a pod that hung
        row["status"] = "failed"
        rows = asyncio.run(repo.bot_hot_launches(fingerprint, limit=9))
        assert [autostop.outcome(r) for r in rows] == [False, True], path


def test_a_claim_keeps_the_run_before_with_the_way_it_ended():
    data = {"bot_hot": {"fingerprint": "f", "launched": 1}, "bot_hot_ran": {"joined": True}, "completion_reason": "left",
            "status_transition": [{"to": "active"}, {"to": "completed"}], "title": "plan"}
    kept_launches.claim_earlier_run(data)
    assert data["bot_hot_before"] == [{"bot_hot": {"fingerprint": "f", "launched": 1}, "bot_hot_ran": {"joined": True},
                                       "status": "completed", "completion_reason": "left"}]
    assert not {"bot_hot", "bot_hot_ran", "completion_reason"} & data.keys() and data["title"] == "plan"
    plan = {"title": "plan", "scheduled_at": "2026-12-16T15:00:00Z"}
    assert kept_launches.claim_earlier_run(dict(plan)) == plan                                             # a plan that never ran
    launched = int(datetime.now(timezone.utc).timestamp())
    plan_again = {"user_id": 1, "platform": "google_meet", "native_meeting_id": ROOM, "status": "idle", "data": {
        "bot_hot": {"fingerprint": "f", "launched": launched}, "bot_hot_ran": {"join": {"source": "bundle"}},
        "status_transition": [{"to": "joining"}, {"to": "failed"}]}}
    assert [r["status"] for r in kept_launches.hot_launches([plan_again], "f", limit=9)] == ["failed"]   # counted before a claim


def test_another_process_that_writes_the_end_keeps_that_the_bot_joined():
    repo = InMemoryMeetingRepo()
    row = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id=ROOM, data={"bot_hot": {"fingerprint": "f"}}))
    _run_ends(repo, row["id"], "s", "joining", "active")
    _run_ends(repo, row["id"], "s", "completed")
    assert repo._meetings[row["id"]]["data"]["bot_hot_ran"]["joined"] is True


def test_the_runs_kept_on_a_row_are_bounded():
    data = {"bot_hot": {"fingerprint": "f", "launched": 1, "settings": {"a": {"b": "long"}}}, "bot_hot_ran": {"settings": {}, "joined": True}}
    for _ in range(50):
        kept_launches.archive_hot_launch(data, "failed")
    assert len(data["bot_hot_before"]) == 20 and "settings" not in json.dumps(data["bot_hot_before"])


def test_a_bundle_that_never_reports_is_a_failure_in_a_test_room_only():
    silent = lambda reason, **kw: [{**r, "ran": None, **kw} for r in launches([False] * 20, reason=reason)]
    assert autostop.verdict(silent("test_room"), []) and autostop.verdict(silent("everyone"), []) is None
    assert autostop.verdict(silent("test_room", active=True), []) is None                        # it joined: an image that reports nothing
    assert autostop.verdict(silent("test_room", chosen={"reason": "test_room", "join": {"version": "image"}}), []) is None


def test_a_stop_holds_in_a_process_also_when_its_launches_are_gone():
    d, who = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")]), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    repo, now, b = InMemoryMeetingRepo(), [0.0], {"rollout.json": sign(d)}
    h = bots(b, clock=lambda: now[0])
    _seed(repo, resolve(d, d["variants"][0]).fingerprint, [False] * 3)
    assert asyncio.run(h.launch(repo, **who))[0].run.name == "default"
    repo._meetings.clear()
    b["rollout.json"] = sign({**d, "rev": 5})
    now[0] += 61
    choice = asyncio.run(h.launch(repo, **who))[0]
    assert choice.rollout_rev == 5 and choice.run.name == "default" and "test room" in choice.stopped["bad"]


def test_a_failed_look_keeps_what_is_stopped():
    d, who = doc(variants=[variant("bad", match={"test_rooms": True}, join="j2")]), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    repo, now = Launches(), [0.0]
    h = bots({"rollout.json": sign(d)}, clock=lambda: now[0])
    _seed(repo, resolve(d, d["variants"][0]).fingerprint, [False] * 3)
    for repo.down in (False, True):
        choice = asyncio.run(h.launch(repo, **who))[0]
        assert choice.reason == "default" and "test room" in choice.stopped["bad"]
        now[0] += AUTOSTOP_TTL_S
    assert repo.looks == 3                                          # the variant and its default, then the one that failed


def test_the_stop_s_look_has_a_time_limit(monkeypatch):
    monkeypatch.setattr(verdict_watch, "AUTOSTOP_TIMEOUT_S", 0.01)
    repo, d = Launches(), doc(variants=[variant(join="j2")])
    repo.wait = 5
    choice, sent = asyncio.run(bots({"rollout.json": sign(d)}).launch(repo, user_id=1, platform="google_meet", native_meeting_id=ROOM))
    assert sent is None and choice.reason == "stops_unknown"


@pytest.mark.parametrize("change", [
    {"note": "a\x00b"}, {"note": "\ud800"}, {"default": {"settings": {"transcription": {"droppedPhrases": ["a\x00"]}}}},
    {"default": {"settings": {"transcription": {"droppedPhrases": ["\ud800"]}}}}, {"variants": [variant("a\x00")]},
    {"variants": [variant("a b")]}, {"artifacts": {"j\x002": artifact("join", "a")}}, {"artifacts": {"j 2": artifact("join", "a")}},
    {"default": {"settings": {"capture": {"aloneSilenceWindowMs": 600000}}}}])
def test_a_rollout_whose_record_could_fail_a_spawn_or_change_a_bill_is_refused(change):
    assert SETTING_BOUNDS["capture"]["aloneSilenceWindowMs"]["hot"] is False
    with pytest.raises(ValueError):
        usable(doc(**change))


def _fake_source_module(monkeypatch, made):
    module = types.ModuleType("fake_hot_source")

    def factory():
        made.append(Source({}))
        return made[-1]

    def broken():
        raise RuntimeError("no settings")

    module.factory, module.broken, module.not_a_source = factory, broken, lambda: object()
    monkeypatch.setitem(sys.modules, "fake_hot_source", module)


def test_off_unless_a_source_is_named(monkeypatch):
    made = []
    _fake_source_module(monkeypatch, made)
    monkeypatch.setattr(deployment, "_default", None)
    for value in (None, "", "  "):
        monkeypatch.delenv(ENV_SOURCE, raising=False)
        if value is not None:
            monkeypatch.setenv(ENV_SOURCE, value)
        assert isinstance(load_source(), BuiltIn), value
        assert at_boot() is None and default_hot_bots() is None, value
    monkeypatch.setenv(ENV_SOURCE, "fake_hot_source:factory")
    h = at_boot()
    assert isinstance(h, HotBots) and default_hot_bots() is h and h.source is made[-1]
    with pytest.raises(LookupError):
        BuiltIn().link("bundles/x.js")
    assert BuiltIn().read("rollout.json") is None


@pytest.mark.parametrize("value", ["fake_hot_source", "fake_hot_source:", ":factory", "no_such_module_here:factory",
                                   "fake_hot_source:missing", "fake_hot_source:broken", "fake_hot_source:not_a_source"])
def test_a_named_source_that_cannot_be_loaded_stops_the_start(monkeypatch, value):
    _fake_source_module(monkeypatch, [])
    monkeypatch.setattr(deployment, "_default", None)
    monkeypatch.setenv(ENV_SOURCE, value)
    with pytest.raises(Exception):
        at_boot()
    assert default_hot_bots() is None
    from vexa_meeting_api.boot import settings
    from vexa_meeting_api.machinery.infra.declared_settings import ConfigError
    with pytest.raises(ConfigError):
        settings.check_bot_hot_source()


@pytest.mark.parametrize("value", ["gcs", "S3", "s3_source"])
def test_an_unknown_short_name_stops_the_start_and_is_named(monkeypatch, value):
    monkeypatch.setattr(deployment, "_default", None)
    monkeypatch.setenv(ENV_SOURCE, value)
    from vexa_meeting_api.boot import settings
    from vexa_meeting_api.machinery.infra.declared_settings import ConfigError
    with pytest.raises(ConfigError) as refused:
        settings.check_bot_hot_source()
    assert ENV_SOURCE in str(refused.value) and repr(value) in str(refused.value) and "s3" in str(refused.value)
    assert default_hot_bots() is None


def test_what_a_source_returns_is_checked_like_anything_else():
    repo, who = InMemoryMeetingRepo(), dict(user_id=1, platform="google_meet", native_meeting_id=ROOM)
    unsigned = json.dumps({"payload": json.dumps(doc()), "key_id": "k", "signature": ""}).encode()
    other = sign(doc(), key=Ed25519PrivateKey.generate())
    for raw in (json.dumps(doc()).encode(), unsigned, other, b"not json"):
        h = bots({"rollout.json": raw})
        assert asyncio.run(h.rollout(repo)) is None and asyncio.run(h.launch(repo, **who)) is None
    h = bots({"rollout.json": sign(doc(variants=[variant(join="j2")]))})
    choice, sent = asyncio.run(h.launch(repo, **who))
    assert json.loads(sent)["join"]["url"] == "https://s.example/b/bundles/" + "a" * 64 + ".js?sig"


def test_the_numbers_that_hold_agents_back():
    assert (autostop.TEST_ROOM_FAILURES, autostop.ANY_FAILURES, autostop.PER_ACCOUNT, autostop.MIN_LAUNCHES, autostop.WORSE_BY,
            autostop.MIN_Z, VERDICT_GOOD_FOR_S) == (3, 15, 5, 40, 0.10, 2.3, 600)
    # 11 points under the default's and 40 launches a side: luck, by MIN_Z
    assert _worse([True] * 18 + [False] * 22, [True] * 23 + [False] * 17) is None
    assert _worse([True] * 180 + [False] * 220, [True] * 230 + [False] * 170)


def test_the_default_is_read_for_the_variant_s_own_days():
    d = doc(default={"join": "j1"}, variants=[variant(join="j2")])
    default, v = resolve(d, None), resolve(d, d["variants"][0])
    asked = []

    class Repo:
        async def bot_hot_launches(self, fingerprint, **window):
            asked.append((fingerprint, window.get("since"), window.get("until")))
            return launches([True] * 3)

    asyncio.run(autostop.stopped(Repo(), [v], default))
    assert asked == [(v.fingerprint, None, None), (default.fingerprint, T0, T0 + timedelta(minutes=2))]


def test_one_account_does_not_carry_the_default_s_share_either():
    of = lambda user, rows: [{**r, "user_id": user} for r in rows]
    mine = [r for u in range(1, 8) for r in of(u, launches([True, False] * 7))]
    # the other accounts join half on the default as well; account 9 alone always joins
    default = [r for u in range(1, 8) for r in of(u, launches([True, False] * 7, join="j1", reason="default"))]
    default += of(9, launches([True] * 60, join="j1", reason="default"))
    assert _worse([autostop.outcome(r) for r in mine], [autostop.outcome(r) for r in default])
    assert autostop.verdict(mine, default) is None


def test_a_report_is_bounded():
    got = sanitize_report({"settings": {"x" * 9999: 1}, "problems": ["p" * 9999] * 99, "joined": True,
                              "join": {"source": "bundle", "version": "v" * 9999, "requested": {"version": "r" * 9999}}})
    assert len(json.dumps(got)) < 20 * 320 + 1200 and "joined" not in got


def test_nothing_of_it_leaves_by_the_api_or_a_webhook():
    from vexa_meeting_api.meeting.record.projection import SENSITIVE_OMIT_KEYS
    keys = {"bot_hot", "bot_hot_ran", "bot_hot_used", "bot_hot_before"}
    assert keys <= INTERNAL_DATA_KEYS and keys <= SENSITIVE_OMIT_KEYS


def test_a_respawn_and_a_continued_meeting_start_without_the_report_before_and_raise_the_rollout(monkeypatch):
    for path in ("respawn", "continue", "claim"):
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(doc(rev=8))}))
        row = repo._meetings[spawn(repo, runtime)["id"]]
        row["data"]["bot_hot_ran"] = {"joined": True}
        monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(doc(rev=9))}))
        if path == "respawn":
            spawn(repo, runtime, respawn_of=dict(row))
        elif path == "claim":
            row["status"] = "idle"
            spawn(repo, runtime)
        else:
            row["status"] = "completed"
            spawn(repo, runtime, continue_meeting=True)
        assert len(repo._meetings) == 1 and "bot_hot_ran" not in row["data"], path
        assert row["data"]["bot_hot"]["rollout_rev"] == 9 and row["data"]["bot_hot_used"]["rev"] == 9, path


# ── the spawn ─────────────────────────────────────────────────────────────────────────────────

def spawn(repo, runtime, **kw):
    return asyncio.run(request_bot(repo, runtime, **{**SPAWN, "user_id": 1, "platform": "google_meet",
                                                     "native_meeting_id": ROOM, **kw}))


def _normal(spec):
    """A workload spec without what differs between any two spawns."""
    env = json.loads(spec["env"]["VEXA_BOT_CONFIG"])
    for k in ("token", "connectionId", "meeting_id", "botName"):
        env.pop(k, None)
    return {"keys": sorted(spec), "env": sorted(spec["env"]), "profile": spec["profile"],
            "invocation": {k: v for k, v in env.items() if not (isinstance(v, str) and "http://meeting-api" in v)}}


def test_off_or_without_a_rollout_the_spawn_is_the_one_before_hot_bots(monkeypatch):
    specs = []
    monkeypatch.delenv(ENV_SOURCE, raising=False)
    for hot in ("off", "no rollout"):
        monkeypatch.setattr(deployment, "_default", None)
        if hot == "off":
            assert at_boot() is None                              # no source named: the deployment as before hot bots
        else:
            monkeypatch.setattr(deployment, "_default", bots({}))
        repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
        m = spawn(repo, runtime)
        assert "bot_hot" not in repo._meetings[m["id"]]["data"] and ENV_VAR not in runtime.specs[0]["env"]
        specs.append(_normal(runtime.specs[0]))
    assert specs[0] == specs[1]


def test_the_choice_goes_beside_the_invocation_and_on_the_row(monkeypatch):
    plain_runtime = FakeRuntimeClient()
    monkeypatch.setattr(deployment, "_default", None)
    spawn(InMemoryMeetingRepo(), plain_runtime)
    d = doc(variants=[variant("canary", match={"test_rooms": True}, join="j2", join_policy={"google_meet": {"respawnPods": 1}})])
    monkeypatch.setattr(deployment, "_default", bots({"rollout.json": sign(d)}))
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    m = spawn(repo, runtime)
    env = runtime.specs[0]["env"]
    conforms(json.loads(env[ENV_VAR]), "Launch")
    assert _normal(runtime.specs[0])["invocation"] == _normal(plain_runtime.specs[0])["invocation"]
    data = repo._meetings[m["id"]]["data"]
    assert (data["bot_hot"]["variant"], data["bot_hot"]["reason"]) == ("canary", "test_room")
    assert meet_respawn.KEY not in data                                     # one pod: no respawn block
    assert {"bot_hot", "bot_hot_ran"} <= INTERNAL_DATA_KEYS
    from vexa_meeting_api.meeting.record.projection import SENSITIVE_OMIT_KEYS
    assert {"bot_hot", "bot_hot_ran"} <= SENSITIVE_OMIT_KEYS


def test_a_meet_respawn_reads_the_launch_then_env_then_default(monkeypatch):
    for k in ("PODS", "DELAYS_S", "WINDOW_S"):
        monkeypatch.delenv(f"VEXA_MEET_RESPAWN_{k}", raising=False)
    d = meet_respawn.policy()
    assert (d.pods, d.delays_s, d.window_s) == (3, (30.0, 60.0), 900.0)
    monkeypatch.setenv("VEXA_MEET_RESPAWN_PODS", "2")
    monkeypatch.setenv("VEXA_MEET_RESPAWN_DELAYS_S", "10,20")
    p = meet_respawn.launch_policy({"bot_hot": {"join_policy": {"google_meet": {"respawnPods": 4}}}})
    assert (p.pods, p.delays_s, p.window_s) == (4, (10.0, 20.0), 900.0)
    assert meet_respawn.policy().pods == 2


# ── the bot's report ─────────────────────────────────────────────────────────────────────────

def test_the_report_lands_beside_the_choice():
    report = json.loads((CONTRACT / "golden/Report.fallback.json").read_text())
    report["junk"] = {"a": 1}
    report["join"]["fallback_detail"] = "x" * 2000
    sink = LifecycleSink()
    rec = sink.apply({"connection_id": "s", "status": "joining", "bot_hot": report})
    ran = rec.data["bot_hot_ran"]
    conforms(ran, "Report")
    assert "junk" not in ran and len(ran["join"]["fallback_detail"]) == 500
    sink.apply({"connection_id": "s", "status": "awaiting_admission", "bot_hot": "nonsense"})
    assert rec.data["bot_hot_ran"] == ran                                   # a bad report changes nothing
    assert "bot_hot_ran" not in LifecycleSink().apply({"connection_id": "t", "status": "joining"}).data


# ── one language's own values ────────────────────────────────────────────────────────────────────

def test_one_language_has_its_own_values_held_to_the_same_table():
    d = doc(variants=[variant(settings_by_language={
        "en": {"teams": {"submitIntervalSec": 1, "minAudioSec": 99}, "transcription": {"reconfirmSec": 5}},
        "English": {"teams": {"submitIntervalSec": 1}}, "ru": {}})])
    c = pick(d)
    assert c.run.settings_by_language == {"en": {"teams": {"submitIntervalSec": 1}}}
    assert len(c.run.problems) == 3 and not c.run.is_image                  # bound, not per language, not a code
    launch = launch_document(c, lambda k: k)
    assert launch["settingsByLanguage"] == c.run.settings_by_language
    conforms(launch, "Launch")
    assert c.record()["settings_by_language"] == c.run.settings_by_language


def test_a_rollout_without_languages_reads_as_before():
    with_, without = pick(doc(variants=[variant(settings_by_language={"en": {"teams": {"submitIntervalSec": 1}}})])), pick(doc(variants=[variant()]))
    assert with_.run.fingerprint != without.run.fingerprint                 # other values: counted on their own
    assert "settings_by_language" not in without.record() and "settingsByLanguage" not in launch_document(without, str)


def test_the_report_names_the_language_values():
    raw = {"settings": {}, "problems": [], "settings_by_language": {"en": {"teams": {"submitIntervalSec": 1}}, "xx1": {}}}
    assert sanitize_report(raw)["settings_by_language"] == {"en": {"teams": {"submitIntervalSec": 1}}}
    assert "settings_by_language" not in sanitize_report({"settings": {}, "settings_by_language": "nonsense"})


def test_a_value_the_table_keeps_for_the_deployment_refuses_the_rollout_by_name():
    """Marked ``hot: false`` in the bot's table: whatever the value, in settings or for one language, the rollout is refused."""
    with pytest.raises(ValueError, match="aloneSilenceWindowMs is set by the deployment"):
        usable(doc(variants=[variant(settings={"capture": {"aloneSilenceWindowMs": 120000}})]))
    with pytest.raises(ValueError, match="settings_by_language.en.capture"):          # never per language either
        usable(doc(variants=[variant(settings_by_language={"en": {"capture": {"aloneSilenceWindowMs": 600000}}})]))
    d = doc(variants=[variant(settings={"capture": {"aloneSilenceWindowMs": 120000}})])
    assert not_hot(resolve(d, d["variants"][0])) == ["settings.capture.aloneSilenceWindowMs"]
    assert not_hot(resolve(doc(), None)) == []
    assert {(g, n) for g, fs in SETTING_BOUNDS.items() for n, b in fs.items() if b.get("hot") is False} == {
        ("capture", "aloneSilenceWindowMs")}


def test_a_rollout_may_set_how_long_a_bot_waits_that_never_heard_anybody():
    """Billed time, and hot all the same: one of the two exceptions the bot's table makes."""
    settings = {"capture": {"neverHeardWindowMs": 1_200_000}}
    d = doc(variants=[variant(settings=settings)])
    usable(d)
    launch = launch_document(pick(d), lambda k: k)
    assert launch["settings"] == settings
    conforms(launch, "Launch")
    assert not_hot(resolve(d, d["variants"][0])) == []
    assert "settings" not in launch_document(pick(doc(variants=[variant()])), lambda k: k)          # without it: the image's own
    for value in (600_000, 14_400_000):
        assert pick(doc(variants=[variant(settings={"capture": {"neverHeardWindowMs": value}})])).run.settings == {
            "capture": {"neverHeardWindowMs": value}}
    for value in (599_999, 14_400_001, 900_000.5, "900000", True):
        run = pick(doc(variants=[variant(settings={"capture": {"neverHeardWindowMs": value}})])).run
        assert not run.settings and len(run.problems) == 1, value


def test_a_rollout_may_set_how_long_silence_lasts_while_people_are_shown():
    """Billed time, and hot all the same; 0 switches it off, and nothing between 0 and 600000 is taken."""
    settings = {"capture": {"peopleStillHereWindowMs": 3_600_000}}
    d = doc(variants=[variant(settings=settings)])
    usable(d)
    launch = launch_document(pick(d), lambda k: k)
    assert launch["settings"] == settings
    conforms(launch, "Launch")
    assert not_hot(resolve(d, d["variants"][0])) == []
    for value in (0, 600_000, 7_200_000):
        assert pick(doc(variants=[variant(settings={"capture": {"peopleStillHereWindowMs": value}})])).run.settings == {
            "capture": {"peopleStillHereWindowMs": value}}
    for value in (-1, 1, 599_999, 7_200_001, 600_000.5, "600000", True):
        run = pick(doc(variants=[variant(settings={"capture": {"peopleStillHereWindowMs": value}})])).run
        assert not run.settings and len(run.problems) == 1, value


# ── audio after the join ─────────────────────────────────────────────────────────────────────────

def _joined(capture="c2", status="completed", **ran):
    return {"status": status, "chosen": {"reason": "everyone", "join": {"version": "image"}, "capture": {"version": capture}},
            "ran": {"capture": {"source": "bundle"}, "joined": True, **ran}}


def test_a_capture_bundle_that_joined_and_heard_nothing_failed():
    five = autostop.AUDIO_WITHIN_MS
    assert autostop.outcome(_joined(audio_ms=3_000)) is True
    assert autostop.outcome(_joined(audio_ms=five + 1)) is False                  # audio came, too late
    assert autostop.outcome(_joined(no_audio_ms=five)) is False                   # in for 5 minutes, nothing heard
    assert autostop.outcome(_joined(no_audio_ms=60_000)) is True                  # left sooner: not judged by it
    assert autostop.outcome(_joined()) is True                                    # an image that does not report it
    assert autostop.outcome(_joined(status="active", no_audio_ms=five * 3)) is True   # not over: as before
    assert autostop.outcome(_joined(capture="image", no_audio_ms=five * 3)) is True   # the image's capture: as before
    silent = [{**r, "ran": {**r["ran"], "no_audio_ms": five}} for r in launches([True] * 15)]
    assert autostop.verdict(silent, []) is None                                   # a join bundle only: audio not judged
    deaf = [{**_joined(no_audio_ms=five), "launched_at": r["launched_at"], "user_id": r["user_id"], "platform": r["platform"],
             "native_meeting_id": r["native_meeting_id"], "stop_requested": None, "reason": None, "active": True}
            for r in launches([True] * 15)]
    assert "not joined" in autostop.verdict(deaf, [])


def test_the_audio_report_lands_with_the_launch_and_is_kept_when_the_meeting_goes_on():
    sink = LifecycleSink()
    report = {"settings": {}, "problems": [], "capture": {"source": "bundle", "version": "c2"}}
    sink.apply({"connection_id": "s", "status": "joining", "bot_hot": report})
    sink.apply({"connection_id": "s", "status": "active", "bot_hot": {**report, "no_audio_ms": 0}})
    rec = sink.apply({"connection_id": "s", "status": "completed", "completion_reason": "stopped",
                      "bot_hot": {**report, "audio_ms": 4_200, "junk": 1}})
    ran = rec.data["bot_hot_ran"]
    conforms(ran, "Report")
    assert ran["audio_ms"] == 4_200 and ran["joined"] is True and "no_audio_ms" not in ran and "junk" not in ran
    for bad in (-1, 1.5, "3", True, 2**60):
        assert "audio_ms" not in sanitize_report({**report, "audio_ms": bad})
    data = {"bot_hot": {"fingerprint": "f", "variant": "v"}, "bot_hot_ran": {**ran, "confirm": "same"}}
    kept = kept_launches.archive_hot_launch(data, "completed")["bot_hot_before"][-1]["bot_hot_ran"]
    assert kept["audio_ms"] == 4_200 and kept["confirm"] == "same"


# ── audio after the join, judged while the launch runs (VEXA_BOT_HOT_AUDIO_WITHIN_S) ─────────────

def test_the_audio_window_setting_is_off_unset_and_held_to_its_bounds():
    assert autostop.audio_live_ms({}) is None
    assert autostop.audio_live_ms({"VEXA_BOT_HOT_AUDIO_WITHIN_S": "five"}) is None
    assert autostop.audio_live_ms({"VEXA_BOT_HOT_AUDIO_WITHIN_S": "120"}) == 120_000
    assert autostop.audio_live_ms({"VEXA_BOT_HOT_AUDIO_WITHIN_S": "1"}) == 60_000
    assert autostop.audio_live_ms({"VEXA_BOT_HOT_AUDIO_WITHIN_S": "99999"}) == 3_600_000


def test_a_running_capture_bundle_with_no_audio_past_the_window_failed(monkeypatch):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    long_ago, just_now = now - timedelta(minutes=10), now - timedelta(seconds=30)

    def running(joined_at, **ran):
        return {**_joined(status="active", audio_signal=True, **ran), "joined_at": joined_at}

    # unset: today's behaviour, a running launch that joined is in the meeting
    monkeypatch.setattr(autostop.thresholds, "AUDIO_LIVE_MS", None)
    assert autostop.outcome(running(long_ago)) is True
    monkeypatch.setattr(autostop.thresholds, "AUDIO_LIVE_MS", 120_000)
    assert autostop.outcome(running(long_ago)) is False                            # 10 min in, nothing heard
    assert autostop.outcome(running(just_now)) is True                             # still inside the window
    assert autostop.outcome(running(long_ago, audio_ms=5_000)) is True             # audio came in time
    assert autostop.outcome(running(long_ago, audio_ms=200_000)) is False          # audio came, too late
    no_signal = {**_joined(status="active"), "joined_at": long_ago}                # an image that does not send it
    assert autostop.outcome(no_signal) is True
    image_capture = {**_joined(capture="image", status="active", audio_signal=True), "joined_at": long_ago}
    assert autostop.outcome(image_capture) is True
    # the window applies to ended launches as well
    assert autostop.outcome(_joined(audio_ms=150_000)) is False


def test_hot_launches_carry_when_the_running_launch_joined():
    data = {"bot_hot": {"fingerprint": "f", "launched": 1_000, "trail_from": 1},
            "status_transition": [{"to": "active", "timestamp": "2026-01-01T00:00:00Z"},
                                  {"to": "joining", "timestamp": "2026-12-20T10:00:00Z"},
                                  {"to": "active", "timestamp": "2026-12-20T10:01:00.500000Z"}]}
    rows = kept_launches.hot_launches([{"data": data, "status": "active", "user_id": 1, "platform": "google_meet",
                                "native_meeting_id": "m"}], "f", limit=10)
    assert rows[0]["joined_at"] == datetime(2026, 12, 20, 10, 1, 0, 500000)
    data["status_transition"] = data["status_transition"][:2]
    rows = kept_launches.hot_launches([{"data": data, "status": "joining", "user_id": 1, "platform": "google_meet",
                                "native_meeting_id": "m"}], "f", limit=10)
    assert rows[0]["joined_at"] is None


def test_a_repeated_active_with_the_first_audio_keeps_the_report_and_moves_nothing():
    sink = LifecycleSink()
    report = {"settings": {}, "problems": [], "capture": {"source": "bundle", "version": "c2"}, "audio_signal": True}
    sink.apply({"connection_id": "s", "status": "joining", "bot_hot": report})
    sink.apply({"connection_id": "s", "status": "active", "bot_hot": {**report, "no_audio_ms": 0}})
    trail = list(sink.store.get("s").status_transition)
    change = sink.apply_change({"connection_id": "s", "status": "active", "bot_hot": {**report, "audio_ms": 2_000}})
    assert change.no_op and change.hot_report
    assert change.record.bot_hot_ran["audio_ms"] == 2_000 and change.record.bot_hot_ran["audio_signal"] is True
    assert list(change.record.status_transition) == trail
    again = sink.apply_change({"connection_id": "s", "status": "active", "bot_hot": {**report, "audio_ms": 9_000}})
    assert again.no_op and not again.hot_report and again.record.bot_hot_ran["audio_ms"] == 2_000
    plain = sink.apply_change({"connection_id": "s", "status": "active"})
    assert plain.no_op and not plain.hot_report
    assert "audio_signal" not in sanitize_report({**report, "audio_signal": "yes"})
