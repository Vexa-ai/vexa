"""A write addressed by (platform, native id) reads only the rows on that link, not the person's list.

The person's meeting list with full data is the read shape that once ran the service out of memory
on a large account; finding which row a write is for needs only that link's ids and statuses.

Drives the collector ``create_app`` over the in-memory fake, OFFLINE (TestClient, no docker/DB).
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER, OTHER = 7, 9
H = {"x-user-id": str(USER)}
PLAT, NATIVE = "google_meet", "abc-defg-hij"


class _CountingStore(InMemoryTranscriptStore):
    list_reads = 0

    async def list_meetings(self, *a, **kw):
        type(self).list_reads += 1
        return await super().list_meetings(*a, **kw)


class _Bus:
    async def publish(self, *_a):
        return 0


def test_patch_by_link_takes_the_newest_owned_row_without_reading_the_list():
    store = _CountingStore()
    for i in range(30):
        store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=f"other-{i}",
                           status="completed", created_at=f"2026-08-01T00:{i:02d}:00Z")
    older = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NATIVE,
                               status="completed", created_at="2026-08-02T00:00:00Z")
    newest = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NATIVE,
                                status="idle", created_at="2026-08-03T00:00:00Z")
    store.seed_meeting(user_id=OTHER, platform=PLAT, native_meeting_id=NATIVE,
                       status="idle", created_at="2026-08-04T00:00:00Z")
    _CountingStore.list_reads = 0

    r = TestClient(create_app(store, redis=_Bus())).patch(
        f"/meetings/{PLAT}/{NATIVE}", json={"title": "renamed"}, headers=H)

    assert r.status_code == 200, r.text
    assert r.json()["id"] == newest != older
    assert _CountingStore.list_reads == 0
