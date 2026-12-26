"""HotBots: the deployment's hot bots as the rest of the service uses them. For one launch it reads the
rollout in force, asks what is stopped, chooses a run and hands back the bot's configuration."""
from __future__ import annotations

import os
import time
from typing import Callable, Optional

from vexa_meeting_api.bots.hot import autostop
from vexa_meeting_api.bots.hot.choice import Choice, choose, confirm
from vexa_meeting_api.bots.hot.launch_config import SCHEMA_NAME, encode, fits, launch_document
from vexa_meeting_api.bots.hot.ports import HotSource, LaunchHistory
from vexa_meeting_api.bots.hot.rollout import (
    ROLLOUT_KEY,
    ROLLOUT_RETRY_S,
    ROLLOUT_SCHEMA,
    ROLLOUT_TTL_S,
    usable,
)
from vexa_meeting_api.bots.hot.rollout_memory import RolloutMemory
from vexa_meeting_api.bots.hot.run_shape import IMAGE, IMAGE_RUN
from vexa_meeting_api.bots.hot.run import resolve
from vexa_meeting_api.bots.hot.source import load_source
from vexa_meeting_api.bots.hot.verdict_watch import VerdictWatch
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.hot.signed import SignedHotFile, trusted_keys

ENV_KEYS = "VEXA_BOT_HOT_KEYS"      # the trusted Ed25519 public keys, as a JSON list
SPAN = "bots.hot"


class HotBots:
    def __init__(self, *, source: HotSource, keys: Optional[dict] = None,
                 clock: Callable[[], float] = time.monotonic):
        self.source = source
        self._link = source.link
        self._repo: Optional[LaunchHistory] = None
        self._file = SignedHotFile(
            key=ROLLOUT_KEY, schema=ROLLOUT_SCHEMA, keys=keys or {}, validate=usable, last_used=self._last_used,
            reader=source.read, event="bot_hot_rollout_refused", span=SPAN, clock=clock,
            ttl_s=ROLLOUT_TTL_S, retry_s=ROLLOUT_RETRY_S)
        self._watch = VerdictWatch(clock=clock)
        self._memory = RolloutMemory(clock=clock)
        self._refusals_said: set = set()      # (rev, variant) of refusals logged

    @classmethod
    def from_env(cls, source: Optional[HotSource] = None) -> "HotBots":
        """The deployment's: its source, and the keys ``ENV_KEYS`` trusts."""
        return cls(source=source if source is not None else load_source(),
                   keys=trusted_keys(os.getenv(ENV_KEYS), name=ENV_KEYS))

    async def launch(self, repo: LaunchHistory, **who) -> Optional[tuple[Choice, Optional[str]]]:
        """(the choice, the bot's configuration) for one launch; the bot runs its image on None, for either.
        Every launch made while a rollout is in force has a choice, also under ``off``: its record is how
        the revision survives a restart. Never raises: a failure is logged as ``bot_hot_launch_failed``."""
        try:
            doc = await self.rollout(repo)
            if not doc:
                return None
            _rev, sha256 = self._file.in_use      # the rollout's own, read before anything else is awaited
            if doc.get("off"):
                return self._image(doc, "off", sha256), None
            stopped = await self.stopped(doc, repo)
            if stopped is None:
                return self._image(doc, "stops_unknown", sha256), None
            choice = choose(doc, stopped=stopped.of(who["user_id"]), **who)
            choice.rollout_sha256 = sha256
            self._say_refused(doc, choice)
            config = encode(choice, self._link)
            if not fits(config):
                self._say_failed(f"the configuration of {choice.run.name} is {len(config.encode())} bytes")
                return self._image(doc, "too_large", sha256), None
            return choice, config
        except Exception as e:  # noqa: BLE001 — nothing here may fail a spawn
            self._say_failed(f"{type(e).__name__}: {e}")
            return None

    async def confirm(self, repo: LaunchHistory, recorded, *, user_id: Optional[int]) -> tuple[dict, bool]:
        """(the launch document, whether it is the run recorded) for a bot that asks what to run as it
        starts: the run recorded at its spawn as the rollout resolves it now, with fresh bundle links.
        Never raises: anything that goes wrong answers the image, logged as ``bot_hot_confirm_failed``."""
        try:
            doc = await self.rollout(repo)
            verdict = await self.stopped(doc, repo) if doc and not doc.get("off") else autostop.Verdict()
            stopped = None if verdict is None else (verdict.of(user_id) if user_id is not None else dict(verdict.everyone))
            run, same = confirm(doc, recorded, stopped)
            return launch_document(Choice(run, "confirm", doc["rev"] if doc else 0), self._link), same
        except Exception as e:  # noqa: BLE001 — the bot runs its image
            log_event("bot_hot_confirm_failed", audience="ops", level="error", span=SPAN,
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            same = not isinstance(recorded, dict) or recorded.get("variant") in (None, IMAGE)
            return {"schema": SCHEMA_NAME}, same

    async def rollout(self, repo: Optional[LaunchHistory] = None) -> Optional[dict]:
        """The rollout in force; None: bots run their image."""
        self._repo = repo or self._repo
        return await self._file.current()

    async def stopped(self, doc: dict, repo: Optional[LaunchHistory]) -> Optional[autostop.Verdict]:
        """The automatic stop's verdict on ``doc``; None when it is not known, which is not «nothing is stopped»."""
        return await self._watch.stopped(doc, repo)

    def to_remember(self, choice: Choice, user_id: int) -> dict:
        """``bot_hot_used`` for the row of this launch, as a patch; empty when enough rows hold it."""
        return self._memory.to_remember(choice, user_id)

    def remembered(self, choice: Choice, user_id: int) -> None:
        """The row with ``to_remember``'s patch is in the database."""
        self._memory.remembered(choice, user_id)

    async def _last_used(self) -> Optional[tuple]:
        """What the launches remember, so an older rollout is refused after a restart too."""
        return await self._repo.latest_bot_hot_rollout() if self._repo is not None else None

    def _image(self, doc: dict, reason: str, sha256: Optional[str]) -> Choice:
        """The choice of a launch that runs its image while a rollout is in force."""
        return Choice(IMAGE_RUN, reason, doc["rev"], rollout_sha256=sha256)

    def _say_refused(self, doc: dict, choice: Choice) -> None:
        """Logs ``bot_hot_variant_refused`` once per revision and variant: a variant not served because its
        content is stopped, and what ran instead."""
        for name, why in choice.stopped.items():
            if (doc["rev"], name) in self._refusals_said:
                continue
            self._refusals_said.add((doc["rev"], name))
            variant = next((v for v in doc.get("variants") or [] if v.get("name") == name), None)
            log_event("bot_hot_variant_refused", audience="ops", level="warning", span="bots.hot",
                      fields={"variant": name, "content": resolve(doc, variant).content, "why": why,
                              "ran": choice.run.name, "rev": doc["rev"]})

    def _say_failed(self, error: str) -> None:
        """Logs ``bot_hot_launch_failed``."""
        log_event("bot_hot_launch_failed", audience="ops", level="error", span=SPAN, fields={"error": error[:300]})
