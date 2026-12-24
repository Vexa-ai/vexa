"""What this launch runs: the join code, capture code and values the signed rollout chose for it."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from vexa_meeting_api.bots.spawn.invocation import MAX_BOT_TIME
from vexa_meeting_api.bots.spawn.ports import MeetingRepo
from vexa_meeting_api.bots.spawn.steps.spawn_request import SpawnRequest


@dataclass(frozen=True)
class HotChoice:
    """Empty when hot bots are off, there is no rollout or it says off: the bot runs its image."""

    record: Optional[dict] = None              # data.bot_hot: which variant this launch is
    used: dict = field(default_factory=dict)   # what the row remembers of the variant, for the next launch
    env: dict = field(default_factory=dict)    # beside the invocation, never inside it: an older bot ignores it
    max_active_ms: Optional[int] = None        # the rollout's longest time in the meeting, when it names one
    join_policy: dict = field(default_factory=dict)  # the rollout's own joining waits and retries
    _hot_bots: Any = None
    _variant: Any = None
    _user_id: Optional[int] = None

    def remembered(self) -> None:
        """Tell the rollout that the row now holds ``used``. Called once the row is written."""
        if self.used:
            self._hot_bots.remembered(self._variant, self._user_id)


async def choose_hot_launch(repo: MeetingRepo, ask: SpawnRequest) -> HotChoice:
    """Ask the rollout, on every way a bot starts, and count the launch. A bot with no browser has no code
    to replace."""
    if ask.no_browser:
        return HotChoice()
    from vexa_meeting_api.bots.hot import ENV_VAR, default_hot_bots, without_setting
    from vexa_meeting_api.machinery.infra import metrics

    hot_bots = default_hot_bots()
    if hot_bots is None:
        return HotChoice()
    launch = await hot_bots.launch(repo, user_id=ask.user_id, platform=ask.platform,
                                   native_meeting_id=ask.native_meeting_id, workspace_id=ask.workspace_id)
    metrics.hot_launch(ask.platform, launch[0] if launch is not None else None)
    if launch is None:
        return HotChoice()
    variant, value = launch
    longest = variant.run.settings.get("capture", {}).get("maxActiveMs")
    if longest and (ask.automatic_leave or {}).get(MAX_BOT_TIME):
        # the caller's own limit goes beside it, already held to this value: the bot would put this one over it
        value = without_setting(value, "capture", "maxActiveMs")
    return HotChoice(record=variant.record(), used=hot_bots.to_remember(variant, ask.user_id) or {},
                     env={ENV_VAR: value} if value else {}, max_active_ms=longest,
                     join_policy=variant.run.join_policy,
                     _hot_bots=hot_bots, _variant=variant, _user_id=ask.user_id)
