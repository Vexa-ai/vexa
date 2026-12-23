"""Both stores read a transcript in the order it was said, whichever form each start has."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore
from vexa_meeting_api.outputs.transcripts.segment_time import in_time_order

START = datetime(2026, 6, 20, 9)          # the database's own form: UTC without a zone
T0 = START.replace(tzinfo=timezone.utc).timestamp()
SEGMENTS = [
    {"text": "chat at 5 s", "start": T0 + 5, "end": T0 + 5, "source": "chat"},
    {"text": "said at 8 s", "start": 8.0, "end": 9.0, "source": "deferred"},
    {"text": "said at 2 s", "start": 2.0, "end": 3.0, "source": "deferred"},
]
EXPECTED = ["said at 2 s", "chat at 5 s", "said at 8 s"]


@pytest.mark.parametrize("meeting_start", [START, START.replace(tzinfo=timezone.utc), "2026-06-20T09:00:00Z"])
def test_offsets_and_epoch_seconds_are_put_on_one_clock(meeting_start):
    assert [s["text"] for s in in_time_order(SEGMENTS, meeting_start)] == EXPECTED


def test_without_a_meeting_start_the_offsets_still_have_an_order():
    assert [s["text"] for s in in_time_order(SEGMENTS, None)] == ["said at 2 s", "said at 8 s", "chat at 5 s"]


async def test_the_database_store_reads_in_that_order_with_matching_absolute_times():
    snap = {"id": 1, "platform": "google_meet", "platform_specific_id": "abc", "status": "completed",
            "start_time": START, "end_time": None, "created_at": START, "data": {}}
    by_id = {str(i): dict(s) for i, s in enumerate(SEGMENTS)}
    doc = await SqlAlchemyTranscriptStore(None)._merge_live_segments((snap, by_id, list(by_id)), viewer_is_owner=True)
    assert [s["text"] for s in doc["segments"]] == EXPECTED
    times = [s["absolute_start_time"] for s in doc["segments"]]
    assert times == sorted(times) and times[0].startswith("2026-06-20T09:00:02")
