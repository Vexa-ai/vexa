"""``GET /meetings/completion-summary``, ``has_capture`` on a list row and ``updated_after``."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.cursor import iso
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.meeting.record.projection import has_capture

H = {"x-user-id": "7"}


def _ago(days: float) -> str:
    return iso(datetime.now(timezone.utc) - timedelta(days=days))


@pytest.fixture()
def client():
    store = InMemoryTranscriptStore()

    def add(status, reason=None, *, user=7, platform="google_meet", days=1.0, **data):
        n = len(store._meetings)
        mid = store.seed_meeting(user_id=user, platform=platform, native_meeting_id=f"m-{n}",
                                 status=status, segments=[])
        row = store._meetings[mid]
        row["created_at"] = row["updated_at"] = _ago(days)
        row["data"] = {**({"completion_reason": reason} if reason else {}), **data}

    add("completed", "stopped", recordings=[{"id": 1}])
    add("completed", "stopped", platform="zoom", segments_captured=12)
    add("completed")
    add("failed", "awaiting_admission_timeout")
    add("active", "stopped")  # still running: it has no ending to count
    add("completed", "stopped", days=90)
    add("completed", "stopped", user=8)
    add("completed", "stopped", user=8, transcript_viewers=[7])  # shared, so another account's run
    return TestClient(create_app(store, redis=None))


def _summary(client, **params):
    r = client.get("/meetings/completion-summary", headers=H, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_the_caller_s_own_meetings_of_the_last_30_days_are_counted(client):
    body = _summary(client)
    assert body["total"] == 5
    assert body["by_status"] == {"active": 1, "completed": 3, "failed": 1}
    assert body["by_completion_reason"] == {
        "stopped": 2, "awaiting_admission_timeout": 1, "unrecorded": 1}
    assert body["window"]["since"] < body["window"]["until"]


def test_the_window_and_the_platform_narrow_it(client):
    assert _summary(client, since=_ago(120))["total"] == 6
    assert _summary(client, since=_ago(120), until=_ago(30))["total"] == 1
    assert _summary(client, platform="zoom")["total"] == 1


def test_an_unreadable_bound_is_refused(client):
    r = client.get("/meetings/completion-summary", headers=H, params={"since": "yesterday"})
    assert r.status_code == 422
    r = client.get("/meetings/completion-summary", headers=H, params={"until": "0001-01-05T00:00:00Z"})
    assert r.status_code == 422, "30 days before it is no date"


def test_a_list_row_says_whether_anything_was_captured(client):
    rows = client.get("/meetings", headers=H).json()["meetings"]
    assert {r["native_meeting_id"]: r["has_capture"] for r in rows if r["user_id"] == 7} == {
        "m-0": True, "m-1": True, "m-2": False, "m-3": False, "m-4": False, "m-5": False}
    assert not has_capture({"recording_enabled": True, "recordings": [], "segments_captured": "x"})


def test_a_reader_is_not_told_of_a_recording_kept_from_them():
    data = {"recordings": [{"id": 1}]}
    assert has_capture(data, viewer_is_owner=True) and not has_capture(data)
    assert has_capture({**data, "segments_captured": 3})


def test_updated_after_returns_only_later_changes(client):
    rows = client.get("/meetings", headers=H, params={"updated_after": _ago(30)}).json()["meetings"]
    assert "m-5" not in {r["native_meeting_id"] for r in rows} and len(rows) == 6
    assert client.get("/meetings", headers=H, params={"updated_after": "soon"}).status_code == 422
