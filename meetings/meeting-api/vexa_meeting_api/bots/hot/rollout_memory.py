"""What a restart remembers of the rollout in use: a few launches write its revision and hash to their
meeting rows (``meetings.data.bot_hot_used``), and a starting process reads the newest."""
from __future__ import annotations

import time
from typing import Callable

from vexa_meeting_api.bots.hot.choice import Choice

REMEMBER_ACCOUNTS = 5           # rows of this many accounts per rollout: a deleted account takes its rows along
REMEMBER_AGAIN_S = 3600.0       # after that, one row this often


class RolloutMemory:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._remembered: tuple = (None, 0.0, set())   # (the pair rows hold, when the last was written, their accounts)

    def to_remember(self, choice: Choice, user_id: int) -> dict:
        """``{"bot_hot_used": ...}`` for the row of this launch, or empty when enough rows hold it. Not
        every row: a starting process reads all that have it."""
        pair, at, accounts = self._remembered
        if pair == choice.used() and self._clock() - at < REMEMBER_AGAIN_S and (
                user_id in accounts or len(accounts) >= REMEMBER_ACCOUNTS):
            return {}
        return {"bot_hot_used": choice.used()}

    def remembered(self, choice: Choice, user_id: int) -> None:
        """The row with ``to_remember``'s patch is committed."""
        pair, _at, accounts = self._remembered
        self._remembered = (choice.used(), self._clock(), {user_id, *(accounts if pair == choice.used() else ())})
