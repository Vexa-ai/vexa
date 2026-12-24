"""The times a caller asks for in ``automatic_leave``, held to the longest this launch may last."""
from __future__ import annotations

from dataclasses import replace

from vexa_meeting_api.bots.spawn.invocation import LEAVE_TIMER_CEILING_MS, MAX_BOT_TIME, deployment_max_active_ms
from vexa_meeting_api.bots.spawn.request_options import lobby_budget_ms
from vexa_meeting_api.bots.spawn.steps.hot_choice import HotChoice
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest
from vexa_meeting_api.machinery.infra.logs import log_event

#: The name a caller knows each time by.
ASKED_AS = {
    MAX_BOT_TIME: "max_bot_time",
    "waitingRoomTimeout": "max_wait_for_admission",
    "everyoneLeftTimeout": "max_time_left_alone",
    "noOneJoinedTimeout": "no_one_joined_timeout",
}


def hold_leave_times(ask: SpawnRequest, hot: HotChoice) -> tuple[SpawnRequest, dict[str, int]]:
    """The request with no time over the rollout's longest, or without one the deployment's. The bot raises its own
    cap to the longest of its timers, so any of them would lengthen its stay. A timer also has a ceiling of its own,
    however long the deployment lets a bot stay.

    The second answer names each time that was shortened, with the value that applies, for the meeting's row. Asked
    at every start, so a queued or repeated one follows the limit of that moment. The deployment's own waiting-room
    time is not the caller's and stays."""
    if ask.no_page or not ask.automatic_leave:
        return ask, {}
    longest = hot.max_active_ms or deployment_max_active_ms()
    held = {}
    for name, asked in ask.automatic_leave.items():
        limit = longest if name == MAX_BOT_TIME else min(longest, LEAVE_TIMER_CEILING_MS)
        if asked > limit and not (name == "waitingRoomTimeout" and asked == lobby_budget_ms()):
            held[name] = limit
    if not held:
        return ask, {}
    applies = _as_asked(held)
    log_event("bot_leave_times_held", audience="user", span="bots.create", user_id=ask.user_id,
              meeting_id=f"{ask.platform}/{ask.native_meeting_id}",
              fields={"asked": _as_asked({name: ask.automatic_leave[name] for name in held}), "applies": applies})
    return replace(ask, automatic_leave={**ask.automatic_leave, **held}), applies


def leave_times(ask: SpawnRequest) -> dict[str, int]:
    """The leave times the bot is started with, in the names it reads: the caller's, or the deployment's lobby wait."""
    return ask.automatic_leave or {"waitingRoomTimeout": lobby_budget_ms()}


def recorded_leave_times(ask: SpawnRequest) -> dict[str, int]:
    """``leave_times`` in the caller's names, as the meeting's row keeps them."""
    return _as_asked(leave_times(ask))


def _as_asked(times: dict[str, int]) -> dict[str, int]:
    return {ASKED_AS[name]: ms for name, ms in times.items()}
