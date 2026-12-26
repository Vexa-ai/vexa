"""Whether a stop on this week's bot can reach next week's calendar meeting on the same link.

The stop ends every row that has not ended for (user, platform, link). The calendar plans one occurrence of a
series at a time, so while this week's bot runs the calendar has made no row for next week on that link, and
it plans the next occurrence once this one has ended, also when the person stopped it. A plan for that link
made by hand is not the calendar's and is outside this file.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
LINK = "abc-defg-hij"
DURING = datetime(2026, 7, 8, 15, 30, tzinfo=timezone.utc)      # this week's meeting is on, past the lookback
AFTER = datetime(2026, 7, 8, 16, 30, tzinfo=timezone.utc)       # it is over
FEED = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//EN\r\n"
        "BEGIN:VEVENT\r\nUID:weekly-1\r\nDTSTAMP:20260701T000000Z\r\nDTSTART:20260610T150000Z\r\n"
        "DTEND:20260610T160000Z\r\nSUMMARY:Weekly sync\r\n"
        f"LOCATION:https://meet.google.com/{LINK}\r\nRRULE:FREQ=WEEKLY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def _open_on_link(rows: list[dict]) -> list[dict]:
    return [row for row in rows
            if row.get("native_meeting_id") == LINK and row.get("status") not in ("completed", "failed")]


async def test_while_this_weeks_bot_runs_no_later_occurrence_is_planned_on_its_link():
    store = InMemoryTranscriptStore()
    live = store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id=LINK, status="active",
                              data={"calendar_uid": "weekly-1", "calendar_connection_id": "work",
                                    "calendar_sources": [{"id": "work", "uid": "weekly-1"}],
                                    "scheduled_at": "2026-07-08T15:00:00+00:00"})
    await sync_user(store, USER, parse_ics(FEED, now=DURING), calendar_id="work", calendar_name="Work")
    open_rows = _open_on_link(await store.list_meetings(USER))
    # The stop's set is exactly the running bot's row: nothing planned for a later week is in it.
    assert [row["id"] for row in open_rows] == [live]


@pytest.mark.parametrize("ended", ["completed", "failed"])     # admitted, or stopped on its way in
async def test_after_a_stop_the_next_occurrence_is_still_planned(ended):
    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=USER, platform="google_meet", native_meeting_id=LINK, status=ended,
                       data={"calendar_uid": "weekly-1", "calendar_connection_id": "work",
                             "calendar_sources": [{"id": "work", "uid": "weekly-1"}],
                             "stop_requested": True, "completion_reason": "stopped",
                             "scheduled_at": "2026-07-08T15:00:00+00:00"})
    await sync_user(store, USER, parse_ics(FEED, now=AFTER), calendar_id="work", calendar_name="Work")
    planned = _open_on_link(await store.list_meetings(USER))
    assert len(planned) == 1
    assert planned[0]["data"]["scheduled_at"].startswith("2026-07-15T15:00:00")
