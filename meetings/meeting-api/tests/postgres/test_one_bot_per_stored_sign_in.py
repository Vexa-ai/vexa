"""The deployment's one stored sign-in runs one bot at a time, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

import asyncio

from vexa_meeting_api.bots.spawn.errors import AuthSessionBusy
from tests.postgres.test_seat_count import USER, _run, pytestmark  # noqa: F401

PATH = "s3://profiles/deployment/browser"


def test_a_bot_that_needs_help_still_holds_the_sign_in():
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="needs_help", data={"auth_userdata_path": PATH})
        assert (await c.repo.find_active_by_userdata(PATH))["id"] == mid
        assert await c.repo.count_active_by_userdata(PATH) == 1

    _run(body)


def test_a_row_left_waiting_for_help_long_ago_no_longer_holds_the_sign_in():
    async def body(c):
        mid = await c.row("aaa-aaaa-aaa", status="needs_human_help", data={"auth_userdata_path": PATH})
        await c.sql("UPDATE meetings SET updated_at = now() at time zone 'utc' - interval '2 hours' WHERE id = :id",
                    id=mid)
        assert await c.repo.find_active_by_userdata(PATH) is None
        assert await c.repo.count_active_by_userdata(PATH) == 0

    _run(body)


async def _two_starts(repo, data):
    async def start(user, native):
        return await repo.create_meeting_guarded(user_id=user, platform="google_meet",
                                                 native_meeting_id=native, data=dict(data))
    return await asyncio.gather(start(USER, "aaa-aaaa-aaa"), start(USER + 1, "bbb-bbbb-bbb"),
                                return_exceptions=True)


def test_two_starts_of_two_accounts_on_the_stored_sign_in_give_one_bot():
    async def body(c):
        outcomes = await _two_starts(c.repo, {"auth_userdata_path": PATH})
        assert sorted(type(o).__name__ for o in outcomes) == ["AuthSessionBusy", "dict"]
        started = next(o for o in outcomes if isinstance(o, dict))
        refused = next(o for o in outcomes if isinstance(o, AuthSessionBusy))
        assert refused.conflicting_meeting_id == started["id"]

    _run(body)


def test_a_bot_accounts_sign_in_may_run_in_two_meetings_at_once():
    async def body(c):
        outcomes = await _two_starts(c.repo, {"auth_userdata_path": PATH, "bot_account_id": 3})
        assert [type(o).__name__ for o in outcomes] == ["dict", "dict"]

    _run(body)


def test_a_queued_start_is_refused_while_another_account_runs_on_the_stored_sign_in():
    async def body(c):
        other = await c.repo.create_meeting_guarded(user_id=USER + 1, platform="google_meet",
                                                    native_meeting_id="bbb-bbbb-bbb",
                                                    data={"auth_userdata_path": PATH})
        queued = await c.row("aaa-aaaa-aaa", status="queued", data={"auth_userdata_path": PATH})
        try:
            await c.repo.admit_queued(meeting_id=queued, user_id=USER)
        except AuthSessionBusy as e:
            assert e.conflicting_meeting_id == other["id"]
        else:
            raise AssertionError("the queued start was admitted onto a sign-in another account runs on")
        assert await c.status(queued) == "queued"

    _run(body)
