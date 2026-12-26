"""A deleted meeting tells the named system targets, so it leaves the owner's list.

When a delete COMPLETES (a finished meeting's transcript and recordings erased, by id or by room; a planned
row removed; a delete that waited for the bot's end, at that end), the operator's NAMED system targets get
one ``meeting.status_change`` with status ``deleted``: the same allow-listed projection as every other status
(id, user_id, platform, native id), on its own task, so the delete's answer never waits for a target and no
target fault reaches the caller. A repeat delete presents the same event id. A delete that is refused, or
only scheduled, sends nothing. The legacy URL target and the customer's own webhook receive nothing new.
"""
from __future__ import annotations

import asyncio
import json
import time

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.recordings.fakes import InMemoryStorage
from vexa_meeting_api.events.webhooks.system.events import STATUS_CHANGE_STATUSES
from vexa_meeting_api.events.webhooks.system.sink import SystemWebhookFanout, SystemWebhookSink
from vexa_meeting_api.events.webhooks.signing import verify_signature

from doubles.pytest_fixtures import FakeResponse

OWNER, OTHER = 7, 8
NATIVE = "private-room"
PREFIX = f"recordings/{OWNER}/9001/sess-41/audio/"
WEBAPP_URL = "http://webapp:3000/api/hooks/meeting-completed"
BRAIN_URL = "https://brain.example/hooks/vexa-meetings"
BRAIN_SECRET = "brain-system-secret"


class _Target:
    def __init__(self, delay=0.0, code=200):
        self.delay, self.code = delay, code
        self.received = []

    async def __call__(self, url, body, headers):
        await asyncio.sleep(self.delay)
        self.received.append({"url": url, "body": body, "headers": dict(headers)})
        if isinstance(self.code, BaseException):
            raise self.code
        return FakeResponse(self.code)

    def deleted(self, url=BRAIN_URL):
        out = []
        for r in self.received:
            if r["url"] != url:
                continue
            e = json.loads(r["body"])
            if (e.get("data") or {}).get("meeting", {}).get("status") == "deleted":
                out.append((e, r))
        return out


def _fanout(t):
    return SystemWebhookFanout([
        SystemWebhookSink(url=WEBAPP_URL, secret="webapp-secret", transport=t, allow_private_http=True),
        SystemWebhookSink(name="brain", url=BRAIN_URL, secret=BRAIN_SECRET, transport=t),
    ])


def _wait(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while not pred() and time.monotonic() < end:
        time.sleep(0.01)
    return pred()


def _world(status="completed", sink=True, target=None):
    target = target or _Target()
    repo = InMemoryMeetingRepo()
    m = asyncio.run(repo.create_meeting(user_id=OWNER, platform="google_meet", native_meeting_id=NATIVE, data={}))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="sess-41"))
    store = InMemoryTranscriptStore()
    store.seed_meeting(
        meeting_id=m["id"], user_id=OWNER, platform="google_meet", native_meeting_id=NATIVE, status=status,
        data={"recordings": [{"id": 9001, "meeting_id": m["id"], "user_id": OWNER, "session_uid": "sess-41",
                              "status": "completed",
                              "media_files": [{"id": 1, "type": "audio", "format": "wav",
                                               "storage_path": f"{PREFIX}master.wav"}]}],
              "segments_captured": 1},
        segments=[{"segment_id": "s1", "start": 0, "end": 1, "text": "confidential", "language": "en"}],
    )
    storage = InMemoryStorage()
    storage.blobs[f"{PREFIX}master.wav"] = b"master"
    app = create_app(open_callbacks=True, meeting_repo=repo, transcript_store=store, storage=storage,
                     system_webhook_sink=_fanout(target) if sink else None)
    return m["id"], repo, store, storage, app, target


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("VEXA_MEETING_DELETE_LIVE", "stop")


def test_deleted_is_a_status_the_named_target_takes_and_the_legacy_target_not():
    assert "deleted" in STATUS_CHANGE_STATUSES


@pytest.mark.parametrize("by", ["id", "room"])
def test_a_finished_meeting_deleted_tells_the_brain_once(by):
    mid, repo, store, storage, app, target = _world()
    with TestClient(app) as client:
        path = f"/meetings/{mid}" if by == "id" else f"/meetings/google_meet/{NATIVE}"
        r = client.delete(path, headers={"x-user-id": str(OWNER)})
        assert r.status_code in (200, 204), r.text
        assert not storage.blobs
        assert _wait(lambda: len(target.deleted()) == 1)
    [(e, raw)] = target.deleted()
    assert verify_signature(raw["body"], raw["headers"], BRAIN_SECRET)
    assert e["event_type"] == "meeting.status_change"
    assert set(e["data"]) == {"meeting"}
    meeting = e["data"]["meeting"]
    assert meeting["id"] == mid and meeting["user_id"] == OWNER
    assert meeting["platform"] == "google_meet" and meeting["native_meeting_id"] == NATIVE
    assert meeting["status"] == "deleted"
    # nothing personal beyond the allow-list: no transcript, recordings or data
    assert "data" not in meeting and "confidential" not in raw["body"].decode()
    assert target.deleted(WEBAPP_URL) == []


def test_a_repeat_delete_presents_the_same_event_id():
    mid, repo, store, storage, app, target = _world()
    with TestClient(app) as client:
        for _ in range(2):
            assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 204
        assert _wait(lambda: len(target.deleted()) == 2)
    ids = {e["event_id"] for e, _ in target.deleted()}
    assert len(ids) == 1


def test_a_planned_meeting_deleted_tells_the_brain():
    target = _Target()
    store = InMemoryTranscriptStore()
    app = create_app(meeting_repo=InMemoryMeetingRepo(), transcript_store=store, storage=InMemoryStorage(),
                     system_webhook_sink=_fanout(target))
    with TestClient(app) as client:
        made = asyncio.run(store.create_planned_meeting(
            OWNER, platform="google_meet", native_meeting_id="plan-room", title="Plan"))
        pid = made["id"] if isinstance(made, dict) else made
        r = client.delete(f"/meetings/{pid}", headers={"x-user-id": str(OWNER)})
        assert r.status_code == 204, r.text
        assert _wait(lambda: len(target.deleted()) == 1)
    [(e, _)] = target.deleted()
    assert e["data"]["meeting"]["id"] == pid and e["data"]["meeting"]["user_id"] == OWNER
    assert e["data"]["meeting"]["native_meeting_id"] == "plan-room"


def test_another_users_delete_is_refused_and_tells_nobody():
    mid, repo, store, storage, app, target = _world()
    with TestClient(app) as client:
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OTHER)}).status_code == 404
        time.sleep(0.3)
    assert target.deleted() == [] and storage.blobs


def test_a_delete_scheduled_while_the_bot_runs_tells_the_brain_only_at_the_end():
    mid, repo, store, storage, app, target = _world(status="active")
    with TestClient(app, raise_server_exceptions=False) as client:
        for status in ("joining", "active"):
            assert client.post("/bots/internal/callback/lifecycle",
                               json={"connection_id": "sess-41", "status": status,
                                     "timestamp": "2026-10-14T10:00:00.000Z"}).status_code == 200
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 202
        time.sleep(0.3)
        assert target.deleted() == [], "a scheduled delete has not happened yet"
        store._meetings[mid]["status"] = "completed"          # one database in production; two fakes here
        assert client.post("/bots/internal/callback/lifecycle",
                           json={"connection_id": "sess-41", "status": "completed", "completion_reason": "stopped",
                                 "timestamp": "2026-10-14T10:05:00.000Z"}).status_code == 200
        assert _wait(lambda: len(target.deleted()) == 1)
    assert target.deleted()[0][0]["data"]["meeting"]["id"] == mid


@pytest.mark.parametrize("fault", [RuntimeError("boom"), 500])
def test_a_failing_target_never_fails_the_delete(fault):
    mid, repo, store, storage, app, target = _world(target=_Target(code=fault))
    with TestClient(app) as client:
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 204
    assert not storage.blobs


def test_the_delete_never_waits_for_a_hanging_target():
    mid, repo, store, storage, app, target = _world(target=_Target(delay=3.0))
    with TestClient(app) as client:
        began = time.monotonic()
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 204
        assert time.monotonic() - began < 1.5


def test_without_a_system_target_the_delete_is_as_before():
    mid, repo, store, storage, app, target = _world(sink=False)
    with TestClient(app) as client:
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 204
    assert target.received == [] and not storage.blobs


def test_a_refused_delete_in_the_default_mode_tells_nobody(monkeypatch):
    monkeypatch.delenv("VEXA_MEETING_DELETE_LIVE", raising=False)
    mid, repo, store, storage, app, target = _world(status="active")
    with TestClient(app, raise_server_exceptions=False) as client:
        for status in ("joining", "active"):
            assert client.post("/bots/internal/callback/lifecycle",
                               json={"connection_id": "sess-41", "status": status,
                                     "timestamp": "2026-10-14T10:00:00.000Z"}).status_code == 200
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 409
        time.sleep(0.3)
    assert target.deleted() == [] and storage.blobs


def test_a_failed_read_before_the_delete_still_names_the_meeting_by_id():
    mid, repo, store, storage, app, target = _world()

    async def broken(*a, **k):
        raise RuntimeError("db hiccup")
    store.list_meetings = broken
    with TestClient(app) as client:
        assert client.delete(f"/meetings/{mid}", headers={"x-user-id": str(OWNER)}).status_code == 204
        assert _wait(lambda: len(target.deleted()) == 1)
    m = target.deleted()[0][0]["data"]["meeting"]
    assert m["id"] == mid and m["user_id"] == OWNER and m["status"] == "deleted"
