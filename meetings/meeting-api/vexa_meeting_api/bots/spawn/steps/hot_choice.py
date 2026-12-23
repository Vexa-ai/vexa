"""What this launch runs: the join code, capture code and values the signed rollout chose for it."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from vexa_meeting_api.bots.spawn.ports import MeetingRepo


@dataclass(frozen=True)
class HotChoice:
    """Empty when hot bots are off, there is no rollout or it says off: the bot runs its image."""

    record: Optional[dict] = None              # data.bot_hot: which variant this launch is
    used: dict = field(default_factory=dict)   # what the row remembers of the variant, for the next launch
    env: dict = field(default_factory=dict)    # beside the invocation, never inside it: an older bot ignores it
    _hot_bots: Any = None
    _variant: Any = None
    _user_id: Optional[int] = None

    def remembered(self) -> None:
        """Tell the rollout that the row now holds ``used``. Called once the row is written."""
        if self.used:
            self._hot_bots.remembered(self._variant, self._user_id)


async def choose_hot_launch(repo: MeetingRepo, *, user_id: int, platform: str, native_meeting_id: str,
                            workspace_id: Optional[str]) -> HotChoice:
    """Ask the rollout, on every way a bot starts, and count the launch."""
    from vexa_meeting_api.bots.hot import ENV_VAR, default_hot_bots
    from vexa_meeting_api.machinery.infra import metrics

    hot_bots = default_hot_bots()
    if hot_bots is None:
        return HotChoice()
    launch = await hot_bots.launch(repo, user_id=user_id, platform=platform,
                                   native_meeting_id=native_meeting_id, workspace_id=workspace_id)
    metrics.hot_launch(platform, launch[0] if launch is not None else None)
    if launch is None:
        return HotChoice()
    variant, value = launch
    return HotChoice(record=variant.record(), used=hot_bots.to_remember(variant, user_id) or {},
                     env={ENV_VAR: value} if value else {},
                     _hot_bots=hot_bots, _variant=variant, _user_id=user_id)
