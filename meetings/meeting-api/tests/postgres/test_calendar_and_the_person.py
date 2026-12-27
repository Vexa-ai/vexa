"""What a person does with a calendar's meeting while a sync runs, over the REAL SQL (meeting/record/sql_planned.py,
sql_delete.py): their choice stays. Opt-in: MEETING_API_TEST_DATABASE_URL."""
from __future__ import annotations

import os

import fakeredis.aioredis
import pytest

from vexa_meeting_api.meeting.record import deleted_plans
from vexa_meeting_api.meeting.record.deleted_plans import KEPT_AFTER
from vexa_meeting_api.schedule.calendar_sync import parse_ics, sync_user
from vexa_meeting_api.schedule.calendar_sync.tests import test_deleted_plan as deleted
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


def test_a_deleted_meeting_stays_deleted_until_its_date_is_over():
    async def check(store):
        store._redis = redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
        await deleted._sync(store, deleted._at(deleted.AT))
        (row,) = await store.list_meetings(USER)
        assert await store.delete_planned_meeting(USER, row["id"], by_user=True) is True
        assert (await deleted._sync(store, deleted._at(deleted.AT)))["created"] == 0
        (key,) = await redis.keys("cal:deleted:*")
        assert 24 * 3600 - 3600 < await redis.ttl(key) <= 24 * 3600 + KEPT_AFTER.total_seconds()

        await redis.flushall()
        await deleted._sync(store, deleted._at(deleted.AT))
        assert (await deleted._sync(store))["cancelled"] == 1     # the calendar's own doing leaves no note
        assert await redis.keys("cal:deleted:*") == []

    _with_store(check)


class Down:
    async def set(self, *a, **k):
        raise ConnectionError

    mget = set


def test_a_calendar_is_followed_while_redis_does_not_answer_and_what_was_deleted_goes_again_after():
    async def check(store):
        store._redis = redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
        await deleted._sync(store, deleted._at(deleted.AT))
        (row,) = await store.list_meetings(USER)
        assert await store.delete_planned_meeting(USER, row["id"], by_user=True) is True
        store._redis = Down()
        assert (await deleted._sync(store, deleted._at(deleted.AT)))["created"] == 1
        store._redis = redis
        assert (await deleted._sync(store, deleted._at(deleted.AT)))["cancelled"] == 1
        assert await store.list_meetings(USER) == []

    _with_store(check)


def test_the_notes_of_one_person_are_removed_and_no_one_elses():
    async def check(store):
        await store.forget_deleted_plans(USER)      # without Redis there are none
        store._redis = redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
        data = {"calendar_sources": [{"id": c, "uid": "standup"} for c in ("work", "home")],
                "scheduled_at": deleted.AT.isoformat()}
        for user in (USER, USER * 10):
            await deleted_plans.note(redis, user, data)
        await store.forget_deleted_plans(USER)
        assert await store.deleted_plan_dates(USER, "work", ["standup"]) == {}
        assert await store.deleted_plan_dates(USER * 10, "work", ["standup"]) == {"standup": data["scheduled_at"]}
        assert len(await redis.keys("*")) == 2

    _with_store(check)


def test_a_meeting_is_deleted_also_while_redis_does_not_answer():
    async def check(store):
        await deleted._sync(store, deleted._at(deleted.AT))
        store._redis = Down()
        (row,) = await store.list_meetings(USER)
        assert await store.delete_planned_meeting(USER, row["id"], by_user=True) is True
        store._redis = None
        assert await store.list_meetings(USER) == []

    _with_store(check)
