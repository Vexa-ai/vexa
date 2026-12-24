"""The times a caller asks for in ``automatic_leave``, held to the longest this launch may last."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.errors import LeaveTimeRefused
from vexa_meeting_api.bots.spawn.invocation import LEAVE_TIMER_CEILING_MS, MAX_BOT_TIME, deployment_max_active_ms
from vexa_meeting_api.bots.spawn.request_options import lobby_budget_ms
from vexa_meeting_api.bots.spawn.steps.hot_choice import HotChoice
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest

#: The name a caller knows each time by.
ASKED_AS = {
    MAX_BOT_TIME: "max_bot_time",
    "waitingRoomTimeout": "max_wait_for_admission",
    "everyoneLeftTimeout": "max_time_left_alone",
    "noOneJoinedTimeout": "no_one_joined_timeout",
}


def refuse_longer_times(ask: SpawnRequest, hot: HotChoice) -> None:
    """``LeaveTimeRefused`` for a time over the rollout's longest, or without one the deployment's. The bot raises
    its own cap to the longest of its timers, so any of them would lengthen its stay. A timer also has a ceiling of
    its own, however long the deployment lets a bot stay.

    Only a caller who waits for the answer is refused. A start from the queue, a plan or a respawn follows the
    limit of its moment (``max_bot_time_ms``). The deployment's own waiting-room time is not the caller's."""
    if ask.no_page or not ask.new_meeting or ask.for_plan:
        return
    longest = hot.max_active_ms or deployment_max_active_ms()
    for name, field in ASKED_AS.items():
        limit = longest if name == MAX_BOT_TIME else min(longest, LEAVE_TIMER_CEILING_MS)
        asked = (ask.automatic_leave or {}).get(name) or 0
        if asked > limit and not (name == "waitingRoomTimeout" and asked == lobby_budget_ms()):
            raise LeaveTimeRefused(field, limit)
