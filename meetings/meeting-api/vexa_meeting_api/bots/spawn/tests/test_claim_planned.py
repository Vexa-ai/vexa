"""bot-spawn CLAIM path — sending a bot to a PLANNED meeting upgrades the SAME row.

A planned row (intent status `idle`/`scheduled`, created by POST /meetings or calendar sync) for
the same (user, platform, native) would otherwise collide with the unique partial index at spawn
time (it covers ALL non-terminal statuses). ``create_meeting_guarded`` therefore CLAIMS the planned
row inside the guarded transaction: status flips to `requested`, spawn keys merge OVER the planned
data, and the plan's `title` / `scheduled_at` / `workspace_id` / `auto_join` / `calendar_uid`
survive — plan, workspace bind, and transcript live on ONE row.

Drives the SHIPPED ``request_bot`` over the in-memory fakes, OFFLINE.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.bots.spawn import request_bot
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive

SECRET = "test-admin-token"
USER = 7
PLAT, NID = "google_meet", "abc-defg-hij"
AT = "2026-07-10T15:00:00Z"


def _seed_planned(repo, *, status="scheduled", user_id=USER, mid=101):
    repo._meetings[mid] = {
        "id": mid, "user_id": user_id, "platform": PLAT,
        "native_meeting_id": NID, "platform_specific_id": NID,
        "status": status, "bot_container_id": None,
        "start_time": None, "end_time": None,
        "data": {"title": "Q3 kickoff", "scheduled_at": AT, "workspace_id": "ws-1",
                 "auto_join": True, "calendar_uid": "uid-1"},
        "created_at": "2026-07-08T09:00:00Z", "updated_at": "2026-07-08T09:00:00Z",
    }
    return mid


_KW = dict(user_id=USER, platform=PLAT, native_meeting_id=NID,
           redis_url="redis://r", token_secret=SECRET)


async def test_spawn_claims_planned_row_same_id():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    mid = _seed_planned(repo, status="scheduled")
    meeting = await request_bot(repo, runtime, **_KW)
    assert meeting["id"] == mid                 # SAME row — not a second insert
    assert meeting["status"] == "requested"
    assert len(repo._meetings) == 1


async def test_claim_preserves_planned_keys_and_merges_spawn_keys():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    mid = _seed_planned(repo)
    await request_bot(repo, runtime, **_KW)
    data = repo._meetings[mid]["data"]
    # planned keys survive
    assert data["title"] == "Q3 kickoff"
    assert data["scheduled_at"] == AT
    assert data["workspace_id"] == "ws-1"
    assert data["calendar_uid"] == "uid-1"
    # spawn keys merged over
    assert data["constructed_meeting_url"] == f"https://meet.google.com/{NID}"


@pytest.mark.parametrize("workspace", ["ws-1", None])
async def test_a_start_leaves_a_held_plan_in_its_workspace(workspace):
    repo = InMemoryMeetingRepo()
    mid = _seed_planned(repo)
    repo._table.held_workspaces.add("ws-1")
    for start in (repo.create_meeting_guarded, repo.create_meeting_queued):
        with pytest.raises(LegalHoldActive):
            await start(user_id=USER, platform=PLAT, native_meeting_id=NID, data={"workspace_id": "ws-2"})
        assert (repo._meetings[mid]["status"], repo._meetings[mid]["data"]["workspace_id"]) == ("scheduled", "ws-1")
    meeting = await request_bot(repo, FakeRuntimeClient(), **_KW, workspace_id=workspace)
    assert (meeting["id"], repo._meetings[mid]["data"]["workspace_id"]) == (mid, "ws-1")


async def test_manual_spawn_does_not_mark_far_future_calendar_occurrence_served():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    mid = _seed_planned(repo)
    repo._meetings[mid]["data"]["scheduled_at"] = "2099-07-10T15:00:00+00:00"

    before = datetime.now(timezone.utc)
    await request_bot(repo, runtime, **_KW)
    claimed_at = datetime.fromisoformat(repo._meetings[mid]["data"]["scheduled_at"])
    after = datetime.now(timezone.utc)

    assert before <= claimed_at <= after
    assert repo._meetings[mid]["data"]["calendar_uid"] == "uid-1"
    assert repo._meetings[mid]["data"]["workspace_id"] == "ws-1"


async def test_claim_preserves_calendar_occurrence_within_admission_wait_budget():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    mid = _seed_planned(repo)
    scheduled_at = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=1)
    scheduled_iso = scheduled_at.isoformat()
    repo._meetings[mid]["data"]["scheduled_at"] = scheduled_iso

    await request_bot(repo, runtime, **_KW)

    assert repo._meetings[mid]["data"]["scheduled_at"] == scheduled_iso


async def test_a_plan_made_by_hand_or_with_auto_join_off_keeps_its_time():
    later = "2099-07-10T15:00:00+00:00"
    for patch in ({"calendar_uid": None}, {"auto_join": False}):
        repo = InMemoryMeetingRepo()
        mid = _seed_planned(repo)
        repo._meetings[mid]["data"].update({"scheduled_at": later, **patch})
        await request_bot(repo, FakeRuntimeClient(), **_KW)
        assert repo._meetings[mid]["data"]["scheduled_at"] == later


async def test_the_start_of_a_due_plan_keeps_its_time_whatever_the_waiting_budget():
    repo = InMemoryMeetingRepo()
    mid = _seed_planned(repo)
    at = (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat()
    repo._meetings[mid]["data"]["scheduled_at"] = at
    await request_bot(repo, FakeRuntimeClient(), for_plan=True,
                      automatic_leave={"waitingRoomTimeout": 30_000}, **_KW)
    assert repo._meetings[mid]["data"]["scheduled_at"] == at


@pytest.mark.parametrize("moved_by_user", [False, True])
async def test_calendar_sync_plans_the_later_occurrence_again_after_a_hand_start(moved_by_user):
    """The reported fault, end to end over the fakes: the run ends, the feed still holds next week."""
    from vexa_meeting_api.schedule.calendar_sync.past_runs import finished_row

    repo = InMemoryMeetingRepo()
    mid = _seed_planned(repo)
    later = (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()
    repo._meetings[mid]["data"]["scheduled_at"] = later
    if moved_by_user:
        repo._meetings[mid]["data"].update(
            calendar_scheduled_at=later, scheduled_at=(datetime.now(timezone.utc) + timedelta(days=6)).isoformat())
    event = {"uid": "uid-1", "scheduled_at": later}
    ended_as_that_occurrence = {**repo._meetings[mid], "status": "completed"}
    assert finished_row([ended_as_that_occurrence], event) is not None   # what suppressed it
    await request_bot(repo, FakeRuntimeClient(), **_KW)
    assert finished_row([{**repo._meetings[mid], "status": "completed"}], event) is None


async def test_claim_works_from_idle_too():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    mid = _seed_planned(repo, status="idle")
    meeting = await request_bot(repo, runtime, **_KW)
    assert meeting["id"] == mid and meeting["status"] == "requested"


async def test_claimed_row_counts_toward_cap_next_spawn():
    """After a claim the row is ACTIVE — the next spawn for another meeting hits the cap."""
    from vexa_meeting_api.bots.spawn import MaxBotsExceeded

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _seed_planned(repo)
    await request_bot(repo, runtime, max_concurrent=1, **_KW)
    with pytest.raises(MaxBotsExceeded):
        await request_bot(repo, runtime, user_id=USER, platform=PLAT,
                          native_meeting_id="zzz-zzzz-zzz", redis_url="redis://r",
                          token_secret=SECRET, max_concurrent=1)


async def test_planned_row_does_not_precount_toward_cap():
    """An unclaimed planned row is NOT an active bot — it must not consume cap headroom."""
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _seed_planned(repo)  # scheduled, never claimed
    meeting = await request_bot(repo, runtime, user_id=USER, platform=PLAT,
                                native_meeting_id="zzz-zzzz-zzz", redis_url="redis://r",
                                token_secret=SECRET, max_concurrent=1)
    assert meeting["status"] == "requested"


async def test_cap_still_enforced_on_claim():
    """Claiming a planned row is a spawn — the cap applies to it like any other."""
    from vexa_meeting_api.bots.spawn import MaxBotsExceeded

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _seed_planned(repo)
    # another meeting already running consumes the whole cap
    await request_bot(repo, runtime, user_id=USER, platform=PLAT,
                      native_meeting_id="yyy-yyyy-yyy", redis_url="redis://r",
                      token_secret=SECRET, max_concurrent=1)
    with pytest.raises(MaxBotsExceeded):
        await request_bot(repo, runtime, max_concurrent=1, **_KW)


async def test_other_users_planned_row_not_claimed():
    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _seed_planned(repo, user_id=999)  # someone else's plan on the same link
    meeting = await request_bot(repo, runtime, **_KW)
    assert meeting["id"] != 101       # fresh row for THIS user
    assert repo._meetings[101]["status"] == "scheduled"  # the other plan untouched


async def test_double_spawn_after_claim_still_dedups():
    from vexa_meeting_api.bots.spawn import DuplicateMeeting

    repo, runtime = InMemoryMeetingRepo(), FakeRuntimeClient()
    _seed_planned(repo)
    await request_bot(repo, runtime, **_KW)
    with pytest.raises(DuplicateMeeting):
        await request_bot(repo, runtime, **_KW)
