"""What a person does with a calendar's meeting while a sync runs, over the REAL SQL (meeting/record/sql_planned.py,
sql_delete.py): their choice stays. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import os

import pytest

from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import NOW, USER, _event, _ics
from tests.postgres.test_calendar_shared_link import _with_store

URL = os.getenv("MEETING_API_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set MEETING_API_TEST_DATABASE_URL to an empty Postgres database")

FEED = parse_ics(_ics(_event()), now=NOW)


@pytest.mark.parametrize("bot", [False, True], ids=["switched off", "switched on"])
def test_a_choice_made_while_the_feeds_are_fetched_stays(bot):
    async def check(store):
        await sync_user(store, USER, FEED, calendar_id="work", calendar_name="Work", auto_join_default=not bot)
        read_before = await store.list_meetings(USER)
        await store.update_planned_meeting(USER, read_before[0]["id"], {"auto_join": bot, "auto_join_user_set": True})
        await sync_user(store, USER, FEED, calendar_id="work", calendar_name="Renamed", auto_join_default=not bot,
                        rows=read_before)
        (row,) = await store.list_meetings(USER)
        assert (row["data"]["calendar_name"], row["data"]["auto_join"]) == ("Renamed", bot)

    _with_store(check)
