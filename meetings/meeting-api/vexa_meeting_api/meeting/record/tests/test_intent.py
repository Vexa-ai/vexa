"""PUT /meetings/{platform}/{native_meeting_id}/intent — the USER-owned INTENT phase.

The user dropdown is the source of truth for the pre-FSM states `idle` / `scheduled`. The endpoint
writes meetings.status to `idle`|`scheduled` ONLY and rejects (422) any FSM-owned value, so the
dropdown can never bypass the bot lifecycle FSM. On a genuine change it publishes a FLAT
`meeting.status` frame to the user-scoped redis channel `u:{user_id}:meetings`.

Drives the collector ``create_app`` over the in-memory fake, OFFLINE (TestClient, no docker/DB).
"""
from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
H = {"x-user-id": str(USER)}
PLAT, NID = "google_meet", "abc-defg-hij"
AT = "2026-06-25T18:00:00Z"


class _CaptureRedis:
    """Minimal RedisBus stub — records every publish for assertions."""

    def __init__(self):
        self.published: list[tuple[str, str]] = []

    async def publish(self, channel, data):
        self.published.append((channel, data))


def _client(status="idle"):
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NID, status=status)
    redis = _CaptureRedis()
    return TestClient(create_app(store, redis=redis)), store, redis, mid


# ---- accepts the two intent states -------------------------------------------------

def test_intent_idle_accepted_and_persisted():
    client, store, _redis, mid = _client(status="scheduled")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle"}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"meeting_id": mid, "status": "idle", "scheduled_at": None}
    assert store._meetings[mid]["status"] == "idle"
    # scheduled_at is cleared when going idle
    assert "scheduled_at" not in store._meetings[mid]["data"]


def test_intent_scheduled_stores_at():
    client, store, _redis, mid = _client(status="idle")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "scheduled", "at": AT}, headers=H)
    assert r.status_code == 200, r.text
    assert r.json() == {"meeting_id": mid, "status": "scheduled", "scheduled_at": AT}
    assert store._meetings[mid]["status"] == "scheduled"
    assert store._meetings[mid]["data"]["scheduled_at"] == AT


# ---- rejects FSM-owned values (422) ------------------------------------------------

def test_intent_rejects_fsm_owned_values():
    client, store, _redis, mid = _client(status="idle")
    for bad in ("requested", "joining", "awaiting_admission", "needs_help",
                "active", "stopping", "completed", "failed"):
        r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": bad}, headers=H)
        assert r.status_code == 422, f"{bad}: {r.text}"
        # the row is untouched — the FSM still owns it
        assert store._meetings[mid]["status"] == "idle"


def test_intent_rejects_unknown_value():
    client, _store, _redis, _mid = _client()
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "bogus"}, headers=H)
    assert r.status_code == 422


def test_intent_scheduled_requires_at():
    client, _store, _redis, _mid = _client()
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "scheduled"}, headers=H)
    assert r.status_code == 422


def test_intent_requires_intent_field():
    client, _store, _redis, _mid = _client()
    assert client.put(f"/meetings/{PLAT}/{NID}/intent", json={}, headers=H).status_code == 422


# ---- only a plan is written (409) --------------------------------------------------

@pytest.mark.parametrize("status", ["requested", "joining", "awaiting_admission", "needs_help", "active",
                                    "stopping", "completed", "failed"])
def test_intent_refuses_a_meeting_that_is_not_a_plan(status):
    client, store, redis, mid = _client(status=status)
    for body in ({"intent": "idle"}, {"intent": "scheduled", "at": AT}):
        r = client.put(f"/meetings/{PLAT}/{NID}/intent", json=body, headers=H)
        assert r.status_code == 409, r.text
        assert ("ended" in r.json()["detail"]) == (status in ("completed", "failed"))
    assert store._meetings[mid]["status"] == status
    assert redis.published == []


# ---- owner scoping / identity ------------------------------------------------------

def test_intent_owner_scoped_404():
    client, _store, _redis, _mid = _client()
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle"},
                   headers={"x-user-id": "999"})
    assert r.status_code == 404


def test_intent_requires_user_identity():
    client, _store, _redis, _mid = _client()
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle"})
    assert r.status_code == 401


# ---- publishes the user-channel frame on change ------------------------------------

def test_intent_publishes_user_channel_frame():
    client, _store, redis, mid = _client(status="idle")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "scheduled", "at": AT}, headers=H)
    assert r.status_code == 200
    assert len(redis.published) == 1
    channel, raw = redis.published[0]
    assert channel == f"u:{USER}:meetings"
    frame = json.loads(raw)
    assert frame == {
        "type": "meeting.status",
        "meeting_id": mid,
        "native": NID,
        "status": "scheduled",
        "when": AT,
    }


def test_intent_idempotent_noop_does_not_publish():
    client, _store, redis, _mid = _client(status="idle")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle"}, headers=H)
    assert r.status_code == 200
    assert redis.published == []  # PUT to the current state is a no-op → no fan-out


# ---- PRODUCER pinned to the SHARED ws.v1 golden ------------------------------------
# The published `u:{user_id}:meetings` frame is the SHARED contract every party agrees on. We load the
# sealed golden (meetings/shared/contracts/ws.v1/golden/MeetingStatus.scheduled.json) and assert the frame
# meeting-api PUBLISHES conforms to it — same `type`, same FLAT field set, same per-field types. If
# meeting-api's frame shape drifts from the sealed contract, this fails.

# The flat user-channel field set the contract pins (the golden ALSO carries the legacy-nested
# meeting/payload/user_id/ts mirror; the user-channel publish emits exactly these flat keys).
_WS_FLAT_KEYS = {"type", "meeting_id", "native", "status", "when"}


def test_published_frame_conforms_to_ws_v1_golden():
    from doubles.pytest_fixtures import load_ws_golden

    golden = load_ws_golden("MeetingStatus.scheduled")
    # the golden's flat projection — the exact shape the user-channel forward carries verbatim
    golden_flat = {k: golden[k] for k in _WS_FLAT_KEYS}

    client, _store, redis, mid = _client(status="idle")
    r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "scheduled", "at": AT}, headers=H)
    assert r.status_code == 200
    _channel, raw = redis.published[0]
    frame = json.loads(raw)

    # same message type as the sealed contract
    assert frame["type"] == golden["type"] == "meeting.status"
    # EXACT flat key set — no missing/extra fields vs the golden's flat projection
    assert set(frame.keys()) == _WS_FLAT_KEYS == set(golden_flat.keys())
    # per-field TYPES match the golden (so e.g. meeting_id stays an int, native/status/when stay str)
    for k in _WS_FLAT_KEYS:
        assert type(frame[k]) is type(golden_flat[k]), f"field {k!r} type drifted from ws.v1 golden"
    # and the concrete values for this drive line up with the golden's scheduled case
    assert frame["status"] == golden_flat["status"] == "scheduled"
    assert frame["native"] == NID
    assert frame["when"] == AT
    assert frame["meeting_id"] == mid


# ---- a meeting a bot runs is not planned again ---------------------------------------

def test_intent_refuses_a_meeting_a_bot_is_running():
    """Planned again while its bot runs, the row could be taken by the next launch and that bot would run on
    untracked. Refused as a meeting with a bot in it, and nothing is written or published."""
    for running in ("requested", "joining", "awaiting_admission", "needs_help", "needs_human_help", "active", "stopping"):
        client, store, redis, mid = _client(status=running)
        r = client.put(f"/meetings/{PLAT}/{NID}/intent", json={"intent": "idle"}, headers=H)
        assert r.status_code == 409 and "ended" not in r.json()["detail"], (running, r.text)
        assert store._meetings[mid]["status"] == running and not redis.published, running


def test_every_reader_of_a_running_bot_uses_the_one_set():
    from vexa_meeting_api.bots.spawn.auto_join import sweep as auto_join
    from vexa_meeting_api.outputs.bundle import export as bundle_export
    from vexa_meeting_api.outputs.link import events as link_events
    from vexa_meeting_api.outputs.transcripts import ports
    from vexa_meeting_api.outputs.transcripts import import_ as transcript_import
    from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES

    assert "needs_human_help" in BOT_RUNNING_STATUSES and not {"idle", "scheduled", "completed", "failed"} & BOT_RUNNING_STATUSES
    for one in (ports.BOT_RUNNING_STATUSES, bundle_export.BOT_RUNNING_STATUSES, transcript_import.IN_FLIGHT_STATUSES,
                set(auto_join.LIVE_STATUSES), set(link_events.RUNNING)):
        assert set(one) == BOT_RUNNING_STATUSES
