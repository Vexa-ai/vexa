"""The automatic stop's verdict, kept fresh for the rollout in force: one look at the launches that
every launch waits for, and what a process holds once a look has stopped it."""
from __future__ import annotations

import asyncio
import contextvars
import time
from dataclasses import replace
from typing import Callable, Optional

from vexa_meeting_api.bots.hot import autostop
from vexa_meeting_api.bots.hot.ports import LaunchHistory
from vexa_meeting_api.bots.hot.run_shape import Run
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.hot.signed import LeftBehind

AUTOSTOP_TTL_S = 60.0           # a verdict serves this long before the next look
AUTOSTOP_TIMEOUT_S = 3.0        # the longest a launch waits for a look
AUTOSTOP_RETRY_S = 5.0          # after a look that failed
MAX_LEFT = 4                    # looks past their time that may be left to end by themselves
VERDICT_GOOD_FOR_S = 600.0      # the last verdict, while later looks fail; then no variant until a look answers


class VerdictWatch:
    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._deadline = LeftBehind(most=MAX_LEFT, reads="looks", gave_up="the look gave up")
        self._verdict = autostop.Verdict()
        self._verdict_rev: Optional[int] = None    # the rollout the verdict is on; None: there is none yet
        self._known_at = float("-inf")             # when the last look that answered began
        self._next_look = float("-inf")
        self._looked_at: Optional[int] = None      # the rollout the last look was at
        self._look: Optional[asyncio.Future] = None
        self._held: dict = {}                      # {content: why}: stopped once, stopped for this process's life

    async def stopped(self, doc: dict, repo: Optional[LaunchHistory]) -> Optional[autostop.Verdict]:
        """The verdict on ``doc``, renewed every AUTOSTOP_TTL_S by one shared look. A look that fails keeps
        the last verdict on this rollout for VERDICT_GOOD_FOR_S; with none, None. Without a ``repo`` there
        are no launches to judge by and nothing is stopped."""
        if repo is None:
            return autostop.Verdict()
        while self._look is not None or self._clock() >= self._next_look or self._looked_at != doc["rev"]:
            if self._look is None:
                self._looked_at = doc["rev"]
                self._look = asyncio.create_task(self._look_again(doc, repo), context=contextvars.Context())
                self._look.add_done_callback(lambda _: setattr(self, "_look", None))
            own = self._looked_at == doc["rev"]         # else it looks at the rollout before this one
            await asyncio.shield(self._look)            # a launch that goes away does not end it for the others
            if own:
                break
        known = self._verdict_rev == doc["rev"] and self._clock() - self._known_at < VERDICT_GOOD_FOR_S
        return self._verdict if known else None

    async def _look_again(self, doc: dict, repo: LaunchHistory) -> None:
        """One look: judge the rollout's runs, add what is newly stopped to what is held, say what changed."""
        began = self._clock()
        default = resolve(doc, None)
        runs = [r for r in (*(resolve(doc, v) for v in doc.get("variants") or []), default) if not r.is_image]
        try:
            verdict = await self._judge(repo, runs, default)
        except Exception as e:  # noqa: BLE001 — nothing here may fail a spawn
            self._next_look = self._clock() + AUTOSTOP_RETRY_S
            log_event("bot_hot_autostop_unread", audience="ops", level="error", span="bots.hot",
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            return
        self._next_look = self._clock() + AUTOSTOP_TTL_S
        verdict = self._with_held(verdict, runs)
        self._say_changes(doc, runs, before=self._verdict, after=verdict)
        self._verdict, self._verdict_rev, self._known_at = verdict, doc["rev"], began

    async def _judge(self, repo: LaunchHistory, runs: list[Run], default: Run) -> autostop.Verdict:
        """``autostop.stopped`` within AUTOSTOP_TIMEOUT_S; raises TimeoutError past it."""
        if not runs:
            return autostop.Verdict()
        return await self._deadline.within(autostop.stopped(repo, runs, default), AUTOSTOP_TIMEOUT_S)

    def _with_held(self, verdict: autostop.Verdict, runs: list[Run]) -> autostop.Verdict:
        """The verdict with every content this process ever stopped that the rollout still names."""
        self._held.update(verdict.everyone)
        named = {r.content for r in runs}
        return replace(verdict, everyone={c: why for c, why in self._held.items() if c in named})

    def _say_changes(self, doc: dict, runs: list[Run], *, before: autostop.Verdict, after: autostop.Verdict) -> None:
        """Logs and counts what is new since the verdict before: ``bot_hot_variant_stopped``,
        ``bot_hot_account_stopped``, ``bot_hot_failing``."""
        names: dict = {}
        for r in runs:
            names.setdefault(r.content, []).append(r.name)

        def say(event: str, content: str, **fields) -> None:
            metrics.autostop_event(event)
            log_event(event, audience="ops", level="error", span="bots.hot",
                      fields={"variant": ",".join(names[content]), "content": content, **fields, "rev": doc["rev"]})

        for content, why in after.everyone.items():
            if content not in before.everyone:
                say("bot_hot_variant_stopped", content, why=why)
        for content, whys in after.accounts.items():
            for user_id in whys.keys() - before.accounts.get(content, {}).keys():
                say("bot_hot_account_stopped", content, user_id=user_id, why=whys[user_id])
        for content, whats in after.failing.items():
            for platform in whats.keys() - before.failing.get(content, {}).keys():
                say("bot_hot_failing", content, platform=platform, what=whats[platform])
