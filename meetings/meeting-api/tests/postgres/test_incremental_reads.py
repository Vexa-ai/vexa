"""The incremental reads and the ending counts over the REAL store, so the SQL itself is run. Opt-in:
MEETING_API_TEST_DATABASE_URL, an EMPTY database (postgresql+asyncpg://…)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from tests.postgres.test_listen_calls import URL, _seed, _store

pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")

ME, OTHER = 7, 8


async def test_since_reads_only_rows_flushed_after_it():
    from sqlalchemy import text

    engine, sf, _, store = await _store()
    try:
        (mid,) = await _seed(sf, [(ME, "active", "mine-aaa", {})])
        seg = {"start": 1.0, "end": 2.0, "language": "en"}
        await store.upsert_segments(mid, [{**seg, "segment_id": s, "text": s} for s in ("old", "new", "bare")])
        async with sf() as db:
            await db.execute(text(
                "UPDATE transcriptions SET created_at = created_at - interval '10 minutes' WHERE segment_id = 'old'"))
            await db.execute(text("UPDATE transcriptions SET created_at = NULL WHERE segment_id = 'bare'"))
            await db.commit()
        since = datetime.now(timezone.utc) - timedelta(minutes=5)
        for doc in (await store.get_transcript(ME, "google_meet", "mine-aaa", since=since),
                    await store.get_transcript_by_id(ME, mid, since=since)):
            assert {s["segment_id"] for s in doc["segments"]} == {"new", "bare"}
        # Flushing the old one again moves its time, so the same cursor now finds it.
        await store.upsert_segments(mid, [{**seg, "segment_id": "old", "text": "corrected"}])
        doc = await store.get_transcript(ME, "google_meet", "mine-aaa", since=since)
        assert {s["segment_id"] for s in doc["segments"]} == {"old", "new", "bare"}
    finally:
        await engine.dispose()


async def test_a_message_that_waited_is_told_which_segments_were_stored_since():
    engine, sf, _, store = await _store()
    try:
        mine, other = await _seed(sf, [(ME, "active", "mine-late", {}), (ME, "active", "other-late", {})])
        seg = {"start": 1.0, "end": 2.0, "text": "words", "segment_id": "s1"}
        await store.upsert_segments(mine, [seg])
        now = datetime.now(timezone.utc)
        assert await store.changed_after(mine, ["s1", "s2"], now - timedelta(minutes=5)) == {"s1"}
        assert await store.changed_after(mine, ["s1"], now + timedelta(minutes=5)) == set()
        assert await store.changed_after(other, ["s1"], now - timedelta(minutes=5)) == set()
        assert await store.changed_after(mine, [], now) == set()
    finally:
        await engine.dispose()


async def test_the_ending_counts_and_the_changed_later_list():
    engine, sf, _, store = await _store()
    try:
        ids = await _seed(sf, [
            (ME, "completed", "a", {"completion_reason": "stopped", "recordings": [{"id": 1}]}),
            (ME, "failed", "b", {}),
            (ME, "active", "c", {}),
            (ME, "completed", "room", {"completion_reason": "stopped", "room_principal": {"principal": 9}}),
            (OTHER, "completed", "d", {"completion_reason": "stopped", "transcript_viewers": [ME]}),
        ])
        now = datetime.now(timezone.utc)
        window = {"since": now - timedelta(days=1), "until": now + timedelta(minutes=5)}
        assert await store.completion_summary(ME, **window) == {
            "total": 3, "by_status": {"active": 1, "completed": 1, "failed": 1},
            "by_completion_reason": {"stopped": 1, "unrecorded": 1}}
        assert (await store.completion_summary(ME, platform="zoom", **window))["total"] == 0
        rows, _more = await store.list_meetings(ME, list_view=True, updated_after=now - timedelta(days=1))
        assert {r["id"]: r["has_capture"] for r in rows} == {
            ids[0]: True, ids[1]: False, ids[2]: False, ids[4]: False}
        assert (await store.list_meetings(ME, list_view=True, updated_after=now + timedelta(days=1)))[0] == []
    finally:
        await engine.dispose()
