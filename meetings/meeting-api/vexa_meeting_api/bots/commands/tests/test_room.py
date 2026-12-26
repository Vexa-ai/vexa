"""Which bots a command reaches: the platform is checked first, then the caller's own rows."""
import pytest

from vexa_meeting_api.bots.commands import (
    SUPPORTED_PLATFORMS,
    UnsupportedPlatform,
    active_rows,
    bot_command_channel,
    require_platform,
)
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo


def test_a_platform_no_bot_joins_is_refused_with_the_ones_accepted():
    for platform in SUPPORTED_PLATFORMS:
        require_platform(platform)
    with pytest.raises(UnsupportedPlatform, match="'webex' .* google_meet"):
        require_platform("webex")


async def test_only_the_callers_rows_that_have_not_ended_are_found():
    repo = InMemoryMeetingRepo()

    async def start(user_id):
        return await repo.create_meeting(user_id=user_id, platform="google_meet", native_meeting_id="aaa-bbbb-ccc", data={})

    ended, running, _other = await start(1), await start(1), await start(2)
    await repo.fail_meeting(meeting_id=ended["id"], reason="start_failed")
    assert [r["id"] for r in await active_rows(repo, 1, "google_meet", "aaa-bbbb-ccc")] == [running["id"]]


async def test_a_store_that_finds_only_the_newest_row_still_works():
    class Newest:
        row = {"id": 5}

        async def find_active(self, *room):
            return self.row

    store = Newest()
    assert await active_rows(store, 1, "zoom", "1") == [{"id": 5}]
    store.row = None
    assert await active_rows(store, 1, "zoom", "1") == []


def test_each_meeting_has_its_own_channel():
    assert bot_command_channel(7) == "bot_commands:meeting:7"
