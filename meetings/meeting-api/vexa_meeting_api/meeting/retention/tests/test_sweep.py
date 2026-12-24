"""The sweep: which meetings an age erases, and that a second pass finds nothing left."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.meeting.retention import policy, sweep
from vexa_meeting_api.meeting.retention.sweep import sweep_expired
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)
NOTHING = {"erased": 0, "held": 0, "failed": 0}


class World:
    """The store, and an erase that does the store's part and remembers whom it was asked for."""

    def __init__(self):
        self.store, self.erased, self.fails = InMemoryTranscriptStore(), [], set()

    def meeting(self, mid, days_ago, *, user=7, status="completed", ended=True, workspace=None):
        at = (NOW - timedelta(days=days_ago)).isoformat()
        self.store.seed_meeting(
            meeting_id=mid, user_id=user, platform="google_meet", native_meeting_id=f"r{mid}", status=status,
            start_time=at, end_time=at if ended else None, data={"workspace_id": workspace} if workspace else {},
            segments=[{"segment_id": "s", "start": 0, "end": 1, "text": "said", "language": "en"}])

    async def erase(self, user_id, meeting_id, *, may_defer, account, plans):
        assert (may_defer, account, plans) == (False, True, False)
        if meeting_id in self.fails:
            raise RuntimeError("the store is down")
        await self.store.prepare_completed_artifact_deletion(user_id, meeting_id, account=account)
        await self.store.finalize_completed_artifact_deletion(user_id, meeting_id, account=account)
        self.erased.append(meeting_id)

    async def sweep(self, days=None):
        return await sweep_expired(self.store, self.erase, default_days=days, now=NOW)


@pytest.fixture
def world():
    return World()


async def test_without_an_age_nothing_is_erased(world):
    world.meeting(1, 5000)
    assert await world.sweep() == NOTHING and world.erased == []


async def test_a_second_pass_erases_nothing_again(world):
    world.meeting(1, 31)
    world.meeting(2, 29)
    assert await world.sweep(30) == {**NOTHING, "erased": 1}
    assert await world.sweep(30) == NOTHING
    assert world.erased == [1]


async def test_only_finished_meetings_with_a_time_and_the_start_stands_in_for_a_missing_end(world):
    world.meeting(1, 90, status="active")
    world.meeting(2, 90, status="scheduled")
    world.meeting(3, 90, status="failed", ended=False)
    world.meeting(4, 90)
    world.store._meetings[4].update(start_time=None, end_time=None)
    await world.sweep(30)
    assert world.erased == [3]


async def test_the_workspaces_age_comes_before_the_accounts_and_that_before_the_installs(world):
    world.meeting(1, 50, workspace="w1")
    world.meeting(2, 50)
    world.meeting(3, 50, user=8)
    await world.store.set_age("workspace", "w1", 100, set_by=1)
    await world.store.set_age("account", "7", 40, set_by=1)
    await world.sweep(60)
    assert world.erased == [2]
    await world.store.set_age("workspace", "w1", None, set_by=1)
    await world.sweep(60)
    assert world.erased == [2, 1]


@pytest.mark.parametrize("scope,target", [("meeting", "1"), ("account", "7"), ("workspace", "w1")])
async def test_a_held_meeting_is_kept_and_erased_after_the_hold(world, scope, target):
    world.meeting(1, 90, workspace="w1")
    world.meeting(2, 90, user=8)
    hold = await world.store.place_hold(scope, target, reason="case", placed_by=1, placed_as="operator")
    assert await world.sweep(30) == {**NOTHING, "erased": 1, "held": 1}
    assert world.erased == [2]
    await world.store.lift_hold(hold["id"], lifted_by=1)
    await world.sweep(30)
    assert world.erased == [2, 1]


async def test_one_that_cannot_be_erased_does_not_keep_the_others_and_is_tried_again(world):
    world.meeting(1, 90)
    world.meeting(2, 90)
    world.fails.add(1)
    assert await world.sweep(30) == {**NOTHING, "erased": 1, "failed": 1}
    world.fails.clear()
    assert await world.sweep(30) == {**NOTHING, "erased": 1}


async def test_an_erase_that_left_words_is_not_counted(world):
    world.meeting(1, 90)

    async def does_nothing(*a, **k):
        return {}

    assert await sweep_expired(world.store, does_nothing, default_days=30, now=NOW) == {**NOTHING, "failed": 1}


async def test_a_full_pass_is_followed_by_the_next_at_once(world, monkeypatch):
    monkeypatch.setattr(sweep, "MOST_IN_A_PASS", 2)
    monkeypatch.setattr(sweep, "BATCH", 2)
    for mid in range(1, 6):
        world.meeting(mid, 5000)
    await sweep.sweep_all(world.store, world.erase, default_days=30)
    assert world.erased == [1, 2, 3, 4, 5]


async def test_a_deletion_that_waited_is_done_without_an_age(world):
    world.meeting(1, 1)
    await world.store.wait_for_hold(7, 1)
    assert await world.sweep() == {**NOTHING, "erased": 1}
    assert await world.sweep() == NOTHING


def test_the_day_itself_is_not_past():
    assert not policy.is_past(NOW - timedelta(days=30), 30, NOW)
    assert policy.is_past(NOW - timedelta(days=30, seconds=1), 30, NOW)
