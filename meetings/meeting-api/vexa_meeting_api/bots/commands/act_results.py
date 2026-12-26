"""What became of a command the bot could not carry out (transcript.v1 `ActResult`).

A bot that is told to do something it has no way to do answers with the command's name and
`not_supported`. The answer comes on the bot's own signed stream, so a bot speaks only for its own
meeting. It is kept for whoever sent the command and is never part of the transcript.

A bot from before this answer existed sends nothing: `read` then finds nothing, which means only
that the bot has not said, and whoever asked goes on as they did before.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Optional

from vexa_meeting_api.machinery.infra.logs import log_event

#: How long an answer is kept.
ACT_RESULT_TTL_SEC = 3600
#: The outcomes a bot reports. Any other is dropped: it comes from a bot newer than this service.
OUTCOMES = frozenset({"not_supported"})
#: A command's name as it may be kept and logged; a longer or stranger one is dropped.
ACTION_FORM = re.compile(r"[a-z_]{1,64}")

PREFIX = "acts:result:"


def act_result_key(meeting_id: int, action: str) -> str:
    return f"{PREFIX}{int(meeting_id)}:{action}"


class ActResults:
    """The answers, one per meeting and command, the newest kept. In Redis when `store` is a Redis
    client, so the replica that reads the bot's stream and the one that sent the command see the
    same answer; else in this process.

    An answer is found only by the meeting's row id. Whoever reads one for a person first finds that
    person's own row for the room (`find_active_rows`), as sending the command does."""

    def __init__(self, store: Any = None, *, ttl: int = ACT_RESULT_TTL_SEC,
                 clock: Optional[Callable[[], float]] = None) -> None:
        self._redis = store if hasattr(store, "get") and hasattr(store, "set") else None
        self._ttl = ttl
        self._clock = clock or time.time
        self._local: dict[str, tuple[float, str]] = {}   # key -> (expires at, outcome)

    async def keep(self, meeting_id: int, action: str, outcome: str) -> bool:
        """Keep the bot's answer. False, and nothing kept, for an outcome or a name this service
        does not know. Raises when the store does not answer. Logs `act_result` (span `bots.commands`)."""
        if outcome not in OUTCOMES or not ACTION_FORM.fullmatch(action):
            return False
        key = act_result_key(meeting_id, action)
        if self._redis is not None:
            await self._redis.set(key, outcome, ex=self._ttl)
        else:
            now = self._clock()
            self._local = {k: held for k, held in self._local.items() if held[0] > now}
            self._local[key] = (now + self._ttl, outcome)
        log_event("act_result", audience="user", span="bots.commands", meeting_id=str(meeting_id),
                  fields={"action": action, "outcome": outcome})
        return True

    async def forget(self, meeting_id: int, action: str) -> None:
        """Drop an earlier answer, just before the same command is sent again."""
        key = act_result_key(meeting_id, action)
        if self._redis is not None:
            await self._redis.delete(key)
        else:
            self._local.pop(key, None)

    async def read(self, meeting_id: int, action: str) -> Optional[str]:
        """The outcome the bot reported for this command, or None when it has reported none."""
        key = act_result_key(meeting_id, action)
        if self._redis is not None:
            kept = await self._redis.get(key)
            return kept.decode() if isinstance(kept, bytes) else kept
        expires_at, outcome = self._local.get(key, (0.0, None))
        return outcome if expires_at > self._clock() else None
