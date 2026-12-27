"""Google Meet refusal → the next bot pod, on the same meeting (lifecycle/meet_respawn.py).

OFFLINE — the shipped ``request_bot``, the lifecycle and runtime callbacks, the stop route and the
respawn sweep over the in-memory fakes (no DB, no kernel).
"""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.lifecycle import meet_respawn
from vexa_meeting_api.bots.spawn.respawn_sweep import EveryAccountBusy, respawn_due
from vexa_meeting_api.bots.lifecycle.stop.router import InMemoryCommandPublisher

SECRET = "test-admin-token"
USER = 7
NID = "abc-defg-hij"
KW = dict(redis_url="r", token_secret=SECRET, meeting_api_url="http://meeting-api:8080")
LIFECYCLE = "/bots/internal/callback/lifecycle"
REFUSAL = ("google_meet_join_refused: Google Meet refused the join on 5 of 5 knocks "
           "(CreateMeetingDevice answered HTTP 403); the host never received a request to admit the bot")


def _run(coro):
    return asyncio.run(coro)


def _spawn(repo, runtime, platform="google_meet", **kw):
    return _run(request_bot(repo, runtime, user_id=USER, platform=platform, native_meeting_id=NID,
                            bot_name="Notetaker", **KW, **kw))


def _session(repo, mid, i=-1):
    return [s["session_uid"] for s in repo.sessions if s["meeting_id"] == mid][i]


def _event(sid, status, **extra):
    return {"connection_id": sid, "status": status, "timestamp": "2026-11-02T10:00:00.000Z", **extra}


def _refused(sid, node="node-a"):
    return _event(
        sid, "failed", exit_code=1, failure_stage="joining",
        completion_reason="awaiting_admission_rejected", reason=REFUSAL,
        join_evidence={"reason": "awaiting_admission_rejected", "attribution": "platform_policy",
                       "source": "bot", "stage": "joining", "detail": REFUSAL, "node": node},
    )


ACCOUNT = {"id": "c0ffee" + "0" * 26, "owner": "company", "platform": "google", "state": "ok"}


async def _company(_row):
    return ACCOUNT


def _due(repo, runtime, *, after_s=120, resolve_account=_company):
    later = datetime.now(timezone.utc) + timedelta(seconds=after_s)
    return _run(respawn_due(repo, runtime, token_secret=SECRET, redis_url="r", now=later,
                                         resolve_account=resolve_account))


@pytest.fixture(autouse=True)
def _routing(monkeypatch):
    """These tests run with per-room routing on; test_routing_off_* switch it off."""
    monkeypatch.setenv("VEXA_MEET_ROOM_ROUTING", "1")


@pytest.fixture
def world():
    repo, runtime, pub = InMemoryMeetingRepo(), FakeRuntimeClient(), InMemoryCommandPublisher()
    app = create_app(open_callbacks=True, meeting_repo=repo, runtime=runtime, command_publisher=pub)
    return repo, runtime, TestClient(app, raise_server_exceptions=False)


def _joining(world):
    repo, runtime, client = world
    m = _spawn(repo, runtime)
    sid = _session(repo, m["id"])
    assert client.post(LIFECYCLE, json=_event(sid, "joining")).status_code == 200
    return m["id"], sid


# ── the policy ──────────────────────────────────────────────────────────────────────────────────

def test_policy_defaults_and_bounds(monkeypatch):
    pol = meet_respawn.policy()
    assert (pol.pods, pol.delays_s, pol.window_s) == (3, (30.0, 60.0), 900.0)
    assert [pol.delay_before(n) for n in (2, 3, 4)] == [30.0, 60.0, 60.0]
    monkeypatch.setenv("VEXA_MEET_RESPAWN_PODS", "9")          # out of 1..5 → default
    monkeypatch.setenv("VEXA_MEET_RESPAWN_WINDOW_S", "5")      # out of 60..1800 → default
    pol = meet_respawn.policy()
    assert (pol.pods, pol.delays_s, pol.window_s) == (3, (30.0, 60.0), 900.0)
    monkeypatch.setenv("VEXA_MEET_RESPAWN_PODS", "1")
    assert not meet_respawn.policy().enabled


def test_only_a_meet_refusal_qualifies():
    assert meet_respawn.is_meet_refusal(_refused("s"))
    assert not meet_respawn.is_meet_refusal(_event("s", "failed", reason="host did not admit"))
    assert not meet_respawn.is_meet_refusal({**_refused("s"), "status": "completed"})


# ── the first spawn ─────────────────────────────────────────────────────────────────────────────

def test_an_anonymous_meet_spawn_carries_the_block_and_an_unchanged_spec(world):
    repo, runtime, _ = world
    m = _spawn(repo, runtime, language="de")
    block = repo._meetings[m["id"]]["data"]["meet_respawn"]
    assert block["state"] == "running" and block["attempts"] == []
    assert block["spawn"] == {"bot_name": "Notetaker", "language": "de", "transcription_tier": "realtime"}
    assert "avoidNodes" not in runtime.specs[0]


def test_other_platforms_and_a_disabled_policy_carry_no_block(world, monkeypatch):
    repo, runtime, _ = world
    z = _spawn(repo, runtime, platform="zoom", meeting_url="https://zoom.us/j/123456789")
    assert "meet_respawn" not in repo._meetings[z["id"]]["data"]
    monkeypatch.setenv("VEXA_MEET_RESPAWN_PODS", "1")
    repo2 = InMemoryMeetingRepo()
    g = _spawn(repo2, runtime)
    assert "meet_respawn" not in repo2._meetings[g["id"]]["data"]


# ── a refusal schedules the next pod; the meeting stays joining ─────────────────────────────────

@pytest.mark.parametrize("voice", [True, False])
def test_a_respawned_bot_may_speak_only_where_bots_have_a_voice(world, monkeypatch, voice):
    repo, runtime, client = world
    monkeypatch.setenv("VEXA_BOT_VOICE", "true")
    m = _spawn(repo, runtime, voice_agent_enabled=True)
    sid = _session(repo, m["id"])
    client.post(LIFECYCLE, json=_event(sid, "joining"))
    client.post(LIFECYCLE, json=_refused(sid, node="node-a"))
    if not voice:
        monkeypatch.delenv("VEXA_BOT_VOICE")
    _due(repo, runtime)
    assert len(runtime.specs) == 2
    assert ("voiceAgentEnabled" in json.loads(runtime.specs[1]["env"]["BOT_CONFIG"])) is voice


def test_refusal_keeps_the_meeting_joining_and_the_next_pod_avoids_the_node(world):
    repo, runtime, client = world
    mid, sid1 = _joining(world)
    first_workload = repo._meetings[mid]["bot_container_id"]

    r = client.post(LIFECYCLE, json=_refused(sid1, node="node-a"))
    assert r.status_code == 200 and r.json()["respawn"] == "scheduled", r.text
    row = repo._meetings[mid]
    assert row["status"] == "joining", "nobody is told the meeting failed"
    block = row["data"]["meet_respawn"]
    assert block["state"] == "pending" and len(block["attempts"]) == 1
    assert block["signed_in_pod"] is True and block["attempts"][0]["signed_in"] is False
    assert block["attempts"][0]["node"] == "node-a"
    assert block["attempts"][0]["workload_id"] == first_workload

    # The refused pod exits; the runtime reports it destroyed. That is the attempt's end, not the meeting's.
    r = client.post("/runtime/callback", json={"workloadId": first_workload, "state": "destroyed"})
    assert r.status_code == 200
    assert repo._meetings[mid]["status"] == "joining"

    # The signed-in retry is due at once (guest_prelobby_failure = retry_signed_in, the default).
    assert _due(repo, runtime, after_s=0) == 1
    assert len(runtime.specs) == 2
    assert runtime.specs[1]["avoidNodes"] == ["node-a"]
    row = repo._meetings[mid]
    assert row["status"] == "joining"
    assert row["data"]["meet_respawn"]["state"] == "running"
    sid2 = _session(repo, mid)
    assert sid2 != sid1 and row["bot_container_id"] != first_workload
    # The next pod joins SIGNED-IN as the company account, and the row records it.
    assert row["data"]["bot_account_id"] == ACCOUNT["id"]
    assert row["data"]["auth_userdata_path"] == f"bot-account:{ACCOUNT['id']}"

    # The new bot reports in over the same row and is admitted.
    assert client.post(LIFECYCLE, json=_event(sid2, "joining")).status_code == 200
    r = client.post(LIFECYCLE, json=_event(sid2, "active"))
    assert r.status_code == 200, r.text
    assert repo._meetings[mid]["status"] == "active"


def test_a_refused_signed_in_pod_applies_the_refusal_and_no_anonymous_pod_follows(world):
    """Anonymous pod 1 refused → signed-in pod 2 → refused too → the meeting fails. Never a third,
    anonymous, pod (the default policy still says 3 pods)."""
    repo, runtime, client = world
    mid, sid = _joining(world)
    assert client.post(LIFECYCLE, json=_refused(sid, node="node-a")).json().get("respawn") == "scheduled"
    assert _due(repo, runtime) == 1
    sid = _session(repo, mid)
    assert client.post(LIFECYCLE, json=_event(sid, "joining")).status_code == 200
    r = client.post(LIFECYCLE, json=_refused(sid, node="node-b"))
    assert r.status_code == 200 and "respawn" not in r.json(), r.text
    row = repo._meetings[mid]
    assert row["status"] == "failed"
    block = row["data"]["meet_respawn"]
    assert block["state"] == "exhausted"
    assert [a["signed_in"] for a in block["attempts"]] == [False, True]
    assert len(runtime.specs) == 2, "two pods: anonymous, then signed-in; no third"


async def _pool_busy(_row):
    raise EveryAccountBusy()


def test_a_late_report_from_an_older_bot_changes_nothing(world):
    repo, runtime, client = world
    mid, sid1 = _joining(world)
    client.post(LIFECYCLE, json=_refused(sid1))
    _due(repo, runtime)
    before = repo._meetings[mid]["data"]["meet_respawn"]
    r = client.post(LIFECYCLE, json=_refused(sid1))   # the first bot's redelivered terminal
    assert "respawn" not in r.json()
    assert repo._meetings[mid]["data"]["meet_respawn"] == before


def test_a_refusal_after_the_lobby_is_not_respawned(world):
    repo, runtime, client = world
    mid, sid = _joining(world)
    client.post(LIFECYCLE, json=_event(sid, "awaiting_admission"))
    r = client.post(LIFECYCLE, json=_refused(sid))
    assert "respawn" not in r.json()
    assert repo._meetings[mid]["status"] == "failed"


def _turned_away(sid, detail, **evidence):
    """The bot's terminal for a knock that was answered with a no; `evidence` empty: it names no owner."""
    ev = {"reason": "awaiting_admission_rejected", "source": "bot", "stage": "joining", "detail": detail, **evidence}
    return _event(sid, "failed", exit_code=1, failure_stage="joining",
                  completion_reason="awaiting_admission_rejected", reason=detail,
                  **({"join_evidence": ev} if evidence else {}))


@pytest.mark.parametrize("evidence", [{"attribution": "host_action"}, {}])
def test_a_hosts_no_is_not_respawned_when_the_waiting_room_was_never_reported(world, evidence):
    repo, runtime, client = world
    mid, sid = _joining(world)
    r = client.post(LIFECYCLE, json=_turned_away(sid, "Bot admission was rejected by meeting admin", **evidence))
    assert r.status_code == 200 and "respawn" not in r.json(), r.text
    assert repo._meetings[mid]["status"] == "failed"
    assert _due(repo, runtime) == 0
    assert len(runtime.specs) == 1


@pytest.mark.parametrize("detail, evidence", [
    ("google_meet_error_page: Google Meet showed an error page instead of the meeting", {}),
    ("Google Meet refused the join: this meeting does not admit guests joining from a browser",
     {"reason": "platform_join_refused"}),
])
def test_a_no_of_the_platforms_own_is_still_followed_by_a_signed_in_pod(world, detail, evidence):
    repo, runtime, client = world
    mid, sid = _joining(world)
    r = client.post(LIFECYCLE, json=_turned_away(sid, detail, attribution="exogenous_platform", **evidence))
    assert r.json().get("respawn") == "scheduled", r.text
    assert repo._meetings[mid]["status"] == "joining"
    assert _due(repo, runtime, after_s=0) == 1


# ── stop between pods ───────────────────────────────────────────────────────────────────────────

def test_stop_between_pods_ends_the_meeting_and_starts_nothing(world):
    repo, runtime, client = world
    mid, sid = _joining(world)
    client.post(LIFECYCLE, json=_refused(sid))
    r = client.delete(f"/bots/google_meet/{NID}", headers={"x-user-id": str(USER)})
    assert r.status_code in (200, 202), r.text
    row = repo._meetings[mid]
    assert row["status"] == "failed"
    assert row["data"]["completion_reason"] == "stopped"
    assert row["data"]["meet_respawn"]["state"] == "cancelled"
    assert _due(repo, runtime) == 0
    assert len(runtime.specs) == 1


def test_a_stop_flag_landing_before_the_spawn_fences_it(world):
    repo, runtime, client = world
    mid, sid = _joining(world)
    client.post(LIFECYCLE, json=_refused(sid))
    repo._meetings[mid]["data"]["stop_requested"] = True   # the stop's write, before the sweep
    _due(repo, runtime)
    assert len(runtime.specs) == 1, "the fence refused the workload"
    row = repo._meetings[mid]
    assert row["status"] == "failed" and row["data"]["completion_reason"] == "stopped"


def test_two_passes_at_once_start_one_bot(world):
    """The replicas' lock can be lost in the middle of a pass; both passes then read the row while it is due."""
    repo, runtime, client = world
    _, sid = _joining(world)
    assert client.post(LIFECYCLE, json=_refused(sid)).status_code == 200
    before, read = len(runtime.specs), repo.get_meeting

    async def both():
        together, reads = asyncio.Barrier(2), 0

        async def read_together(meeting_id):
            nonlocal reads
            row, reads = copy.deepcopy(await read(meeting_id)), reads + 1      # a database hands out copies
            if reads <= 2:
                await together.wait()
            return row

        repo.get_meeting = read_together
        later = datetime.now(timezone.utc) + timedelta(seconds=120)
        return await asyncio.wait_for(asyncio.gather(*(
            respawn_due(repo, runtime, token_secret=SECRET, redis_url="r", now=later, resolve_account=_company)
            for _ in range(2))), 5)

    assert sorted(_run(both())) == [0, 1]
    assert len(runtime.specs) == before + 1


def test_a_next_pod_that_cannot_start_fails_the_meeting(world):
    repo, runtime, client = world
    mid, sid = _joining(world)
    client.post(LIFECYCLE, json=_refused(sid))
    runtime._fail = True
    assert _due(repo, runtime) == 0
    assert repo._meetings[mid]["status"] == "failed"


def test_a_next_pod_refused_for_quota_fails_the_meeting_in_the_respawns_words(world):
    from vexa_meeting_api.doors.outbound.stored_text import RESPAWN_HEADS
    repo, runtime, client = world
    mid, sid = _joining(world)
    client.post(LIFECYCLE, json=_refused(sid))
    runtime._quota_exceeded = True
    assert _due(repo, runtime) == 0
    row = repo._meetings[mid]
    assert row["status"] == "failed" and row["data"]["failure_reason"].startswith(RESPAWN_HEADS[0])
    assert row["data"][meet_respawn.KEY]["state"] == "exhausted"


async def _nobody_usable(_row):
    return None


def test_a_failed_official_source_is_never_followed_by_a_browser_bot(world):
    repo, runtime, client = world
    meeting = _spawn(repo, runtime, source={"kind": "invented_source"})
    row = repo._meetings[meeting["id"]]
    assert "meet_respawn" not in row["data"]
    session = _session(repo, meeting["id"])
    for event in (_event(session, "joining"), _refused(session)):
        assert client.post(LIFECYCLE, json=event).status_code == 200
    _due(repo, runtime)
    assert len(runtime.specs) == 1
    assert repo._meetings[meeting["id"]]["status"] == "failed"
