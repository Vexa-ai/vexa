"""Calendar sync and the .ics export read the rows they need, not the person's whole history.

Sync can change only a planned row, so it reads the planned rows; the export reads its one row.

Drives the collector ``create_app`` over the in-memory fake, OFFLINE (TestClient, no docker/DB).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

H = {"x-user-id": "7", "X-User-Features": "rooms"}
AT = "2026-07-10T15:00:00Z"


class _RecordingStore(InMemoryTranscriptStore):
    def __init__(self):
        super().__init__()
        self.list_calls: list[dict] = []

    async def list_meetings(self, *a, **kw):
        self.list_calls.append(kw)
        return await super().list_meetings(*a, **kw)


class _Bus:
    async def publish(self, *_a):
        return 0


def _world():
    store = _RecordingStore()
    for i in range(5):
        store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id=f"past-{i}", status="completed")
    client = TestClient(create_app(store, redis=_Bus()))
    r = client.post("/meetings", json={"title": "Install sync", "scheduled_at": AT, "auto_join": False,
                                       "room": "s-room1"}, headers=H)
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    client.patch(f"/meetings/{mid}", json={"calendar_event_ref": "evt123abc"}, headers=H)
    store.list_calls.clear()
    return client, store, mid


def test_calendar_sync_reads_only_planned_rows_and_still_moves_the_call():
    client, store, mid = _world()
    r = client.post("/meetings/calendar-sync", headers=H, json={
        "event_id": "evt123abc", "status": "updated", "start": "2026-07-11T09:00:00Z"})
    assert r.status_code == 200 and r.json()["synced"] == [mid]
    assert store._meetings[mid]["data"]["scheduled_at"] == "2026-07-11T09:00:00Z"
    assert [set(c.get("status") or ()) for c in store.list_calls] == [{"idle", "scheduled"}]


def test_the_ics_export_reads_its_one_row():
    client, store, mid = _world()
    r = client.get(f"/meetings/{mid}/ics", headers=H)
    assert r.status_code == 200 and "SUMMARY:Install sync" in r.text
    assert [c.get("meeting_id") for c in store.list_calls] == [mid]
