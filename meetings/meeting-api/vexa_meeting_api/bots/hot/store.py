"""The signed rollout, read from the deployment's source (``port.py``), and the launch configuration made from it."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import time
from dataclasses import replace
from typing import Callable, Optional

import jsonschema

from vexa_meeting_api.bots.hot import IMAGE, IMAGE_RUN, SCHEMA, Choice, choose, confirm, launch_document, not_hot, resolve
from vexa_meeting_api.bots.hot import autostop
from vexa_meeting_api.bots.hot import port
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.bots.hot.signed import SignedHotFile, trusted_keys

log = logging.getLogger(__name__)

ROLLOUT_KEY = "rollout.json"
ROLLOUT_SCHEMA = "bot-hot-rollout.v1"
# How soon a new rollout, "off" included, reaches new launches on each replica. A read that began just before the publish
# returns the old one (at most signed_hot.DEADLINE_S); the next read comes ROLLOUT_TTL_S after it ended and takes at most
# DEADLINE_S: at most 15 + 2 * 3 = 21 s. A failed read in between adds at most DEADLINE_S + ROLLOUT_RETRY_S: 25 s. Between
# reads, and while reads fail, the last good rollout serves.
ROLLOUT_TTL_S = 15.0
ROLLOUT_RETRY_S = 1.0            # after a failed read; hung reads are bounded by signed_hot.MAX_HUNG
AUTOSTOP_TTL_S = 60.0
AUTOSTOP_TIMEOUT_S = 3.0
AUTOSTOP_RETRY_S = 5.0
MAX_LEFT = 4                     # looks past their time that may be left to end by themselves
VERDICT_GOOD_FOR_S = 600.0     # the last verdict, while later looks fail; then no variant, until a look answers
REMEMBER_AGAIN_S = 3600.0
REMEMBER_ACCOUNTS = 5
LONG_LINK = 4000                # the longest URL the contract takes
MAX_CONFIG_BYTES = 64_000      # Linux starts no process with an environment string over 128 KiB


_ROLLOUT = jsonschema.Draft202012Validator({**SCHEMA, "$ref": "#/$defs/Rollout"})


def usable(doc: dict) -> None:
    """Raises on a rollout that not every launch could be made from, so that the last good one stays. One that says ``off`` needs
    nothing else to be right."""
    if doc.get("off") is True:
        return
    if not _storable(doc):
        raise ValueError("a text in it that the database can't store")             # a launch's record would fail the spawn
    for e in _ROLLOUT.iter_errors(doc):
        raise ValueError(f"{e.json_path}: not the contract's ({e.validator})")     # where and which rule, not what stands there
    names = [v["name"] for v in doc["variants"]]
    if len({*names, "default", IMAGE}) != len(names) + 2:
        raise ValueError("two variants with one name")                              # what is stopped goes by name
    for run in (*(resolve(doc, v) for v in doc["variants"]), resolve(doc, None)):
        for where in not_hot(run):
            raise ValueError(f"{run.name}: {where} is set by the deployment's environment, never by a rollout")
        if run.problems:
            raise ValueError(f"{run.name}: {run.problems[0]}")
        if len(_config(Choice(run, "default", doc["rev"]), lambda key: "x" * LONG_LINK).encode()) > MAX_CONFIG_BYTES:
            raise ValueError(f"{run.name}: its configuration is too large")


def _storable(v) -> bool:
    """No NUL and no half of a surrogate pair, in any key or text: Postgres refuses the row."""
    if isinstance(v, str):
        return "\x00" not in v and not any(0xD800 <= ord(c) <= 0xDFFF for c in v)
    if isinstance(v, dict):
        return all(_storable(k) and _storable(x) for k, x in v.items())
    return all(map(_storable, v)) if isinstance(v, list) else True


def _config(choice: Choice, link: Callable[[str], str]) -> str:
    return json.dumps(launch_document(choice, link), ensure_ascii=False, separators=(",", ":"))


class HotBots:
    def __init__(self, *, source: port.HotSource, keys: Optional[dict] = None,
                 clock: Callable[[], float] = time.monotonic):
        self.source = source
        self._link = source.link
        self._clock = clock
        self._repo = None
        self._file = SignedHotFile(
            key=ROLLOUT_KEY, schema=ROLLOUT_SCHEMA, keys=keys or {}, validate=usable, last_used=self._last_used,
            reader=source.read, event="bot_hot_rollout_refused", span="bots.hot", clock=clock,
            ttl_s=ROLLOUT_TTL_S, retry_s=ROLLOUT_RETRY_S)
        self._stopped = autostop.Verdict()
        self._left: set = set()                            # looks past their time, ending by themselves
        self._stopped_rev: Optional[int] = None           # the rollout self._stopped is the verdict on; None: there is none yet
        self._next_stopped = float("-inf")
        self._known_at = float("-inf")                    # when the last look that answered began
        self._held: dict = {}                             # {content: why}: what a verdict once stopped, this process stops for good
        self._refusals_said: set = set()                  # (rev, variant) of refusals logged
        self._looked_at: Optional[int] = None             # the rollout the last look was at
        self._look: Optional[asyncio.Future] = None       # the look at the launches under way
        self._remembered: tuple = (None, 0.0, set())      # (the pair rows hold, when the last was written, their accounts)

    @classmethod
    def from_env(cls, source: Optional[port.HotSource] = None) -> "HotBots":
        return cls(source=source if source is not None else port.load_source(),
                   keys=trusted_keys(os.getenv("VEXA_BOT_HOT_KEYS"), name="VEXA_BOT_HOT_KEYS"))

    # ── the rollout ──
    async def _last_used(self) -> Optional[tuple]:
        # the launches remember it: an older rollout, or another one under its revision, is refused after a restart too
        return await self._repo.latest_bot_hot_rollout() if self._repo is not None else None

    async def rollout(self, repo=None) -> Optional[dict]:
        """The rollout in force (signed_hot.SignedHotFile); None: bots run their image."""
        self._repo = repo or self._repo
        return await self._file.current()

    def to_remember(self, choice: Choice, user_id: int) -> dict:
        """``bot_hot_used`` for the row of this launch, as a patch; empty when enough rows hold it. Not every row: a starting process
        reads all that have it. For each rollout this process comes to, the rows of REMEMBER_ACCOUNTS accounts, since an account
        deleted takes its rows along; after that one row every REMEMBER_AGAIN_S."""
        pair, at, accounts = self._remembered
        if pair == choice.used() and self._clock() - at < REMEMBER_AGAIN_S and (
                user_id in accounts or len(accounts) >= REMEMBER_ACCOUNTS):
            return {}
        return {"bot_hot_used": choice.used()}

    def remembered(self, choice: Choice, user_id: int) -> None:
        """The row with ``to_remember``'s patch is in the database."""
        pair, _at, accounts = self._remembered
        self._remembered = (choice.used(), self._clock(), {user_id, *(accounts if pair == choice.used() else ())})

    async def stopped(self, doc: dict, repo) -> Optional[autostop.Verdict]:
        """autostop's verdict on ``doc``, renewed every AUTOSTOP_TTL_S by one look that every launch waits for, at most
        AUTOSTOP_TIMEOUT_S. A look that fails keeps the last verdict on this rollout for VERDICT_GOOD_FOR_S; with none, None:
        unknown is not «nothing is stopped»."""
        if repo is None:
            return autostop.Verdict()
        while self._look is not None or self._clock() >= self._next_stopped or self._looked_at != doc["rev"]:
            if self._look is None:
                self._looked_at = doc["rev"]
                self._look = asyncio.create_task(self._look_again(doc, repo), context=contextvars.Context())
                self._look.add_done_callback(lambda _: setattr(self, "_look", None))
            own = self._looked_at == doc["rev"]         # else it looks at the rollout before this one
            await asyncio.shield(self._look)            # a launch that goes away does not end it for the others
            if own:
                break
        known = self._stopped_rev == doc["rev"] and self._clock() - self._known_at < VERDICT_GOOD_FOR_S
        return self._stopped if known else None

    async def _within(self, read):
        """``read`` within AUTOSTOP_TIMEOUT_S. ``wait_for`` would also wait for what it cancels to clean up, and a database
        session on a silent connection takes its time over that: here it is left to end by itself, at most MAX_LEFT."""
        if len(self._left) >= MAX_LEFT:
            read.close()
            raise TimeoutError(f"{len(self._left)} earlier looks still hang")
        task = asyncio.create_task(read)
        try:
            await asyncio.wait({task}, timeout=AUTOSTOP_TIMEOUT_S)
        finally:
            if not task.done():
                self._left.add(task)
                task.add_done_callback(self._ended)
                task.cancel()
        if not task.done():
            raise TimeoutError(f"no answer in {AUTOSTOP_TIMEOUT_S} s")
        return task.result()

    def _ended(self, task: asyncio.Task) -> None:
        self._left.discard(task)
        if not task.cancelled():
            task.exception()                      # looked at, so asyncio does not report it

    async def _look_again(self, doc: dict, repo) -> None:
        began = self._clock()
        default = resolve(doc, None)
        runs = [r for r in (*(resolve(doc, v) for v in doc.get("variants") or []), default) if not r.is_image]
        try:
            verdict = await self._within(autostop.stopped(repo, runs, default)) if runs else autostop.Verdict()
        except Exception as e:  # noqa: BLE001 — never a failed spawn
            self._next_stopped = self._clock() + AUTOSTOP_RETRY_S
            log_event("bot_hot_autostop_unread", audience="ops", level="error", span="bots.hot",
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            return
        self._next_stopped = self._clock() + AUTOSTOP_TTL_S
        names: dict = {}
        for r in runs:
            names.setdefault(r.content, []).append(r.name)
        self._held.update(verdict.everyone)
        verdict = replace(verdict, everyone={c: why for c, why in self._held.items() if c in names})
        before = self._stopped

        def say(event: str, content: str, **fields) -> None:
            from vexa_meeting_api.machinery.infra import metrics as _metrics
            _metrics.autostop_event(event)
            log_event(event, audience="ops", level="error", span="bots.hot",
                      fields={"variant": ",".join(names[content]), "content": content, **fields, "rev": doc["rev"]})

        for f, why in verdict.everyone.items():
            if f not in before.everyone:
                say("bot_hot_variant_stopped", f, why=why)
        for f, whys in verdict.accounts.items():
            for user_id in whys.keys() - before.accounts.get(f, {}).keys():
                say("bot_hot_account_stopped", f, user_id=user_id, why=whys[user_id])
        for f, whats in verdict.failing.items():
            for platform in whats.keys() - before.failing.get(f, {}).keys():
                say("bot_hot_failing", f, platform=platform, what=whats[platform])
        self._stopped, self._stopped_rev, self._known_at = verdict, doc["rev"], began

    # ── one launch ──
    async def launch(self, repo, **who) -> Optional[tuple[Choice, Optional[str]]]:
        """(the choice, ``VEXA_BOT_HOT_CONFIG``) for one launch; the bot runs its image on None, for either.
        Every launch made while a rollout is in force has a choice, also under ``off``: its record is how the
        revision survives a restart."""
        try:
            doc = await self.rollout(repo)
            if not doc:
                return None
            _rev, sha256 = self._file.in_use      # doc's own, read before anything else is awaited
            if doc.get("off"):
                return Choice(IMAGE_RUN, "off", doc["rev"], rollout_sha256=sha256), None
            stopped = await self.stopped(doc, repo)
            if stopped is None:
                return Choice(IMAGE_RUN, "stops_unknown", doc["rev"], rollout_sha256=sha256), None
            choice = choose(doc, stopped=stopped.of(who["user_id"]), **who)
            choice.rollout_sha256 = sha256
            self._say_refused(doc, choice)
            config = _config(choice, self._link)
            if len(config.encode()) > MAX_CONFIG_BYTES:
                log_event("bot_hot_launch_failed", audience="ops", level="error", span="bots.hot",
                          fields={"error": f"the configuration of {choice.run.name} is {len(config.encode())} bytes"})
                return Choice(IMAGE_RUN, "too_large", doc["rev"], rollout_sha256=sha256), None
            return choice, config
        except Exception as e:  # noqa: BLE001 — never a failed spawn
            log_event("bot_hot_launch_failed", audience="ops", level="error", span="bots.hot",
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            return None

    def _say_refused(self, doc: dict, choice: Choice) -> None:
        """Logs, once per revision and variant (one revision is one document), a variant this process refused to serve because
        its content is stopped, and what ran instead."""
        for name, why in choice.stopped.items():
            if (doc["rev"], name) in self._refusals_said:
                continue
            self._refusals_said.add((doc["rev"], name))
            variant = next((v for v in doc.get("variants") or [] if v.get("name") == name), None)
            log_event("bot_hot_variant_refused", audience="ops", level="warning", span="bots.hot",
                      fields={"variant": name, "content": resolve(doc, variant).content, "why": why,
                              "ran": choice.run.name, "rev": doc["rev"]})

    async def confirm(self, repo, recorded, *, user_id: Optional[int]) -> tuple[dict, bool]:
        """(bot-hot.v1 ``Launch``, whether it is the run recorded) for a bot that asks what to run as it starts: the run
        recorded at its spawn, as the rollout in force resolves it now (``bot_hot.confirm``), with fresh bundle links. Never
        raises: anything that goes wrong answers the image."""
        try:
            doc = await self.rollout(repo)
            verdict = await self.stopped(doc, repo) if doc and not doc.get("off") else autostop.Verdict()
            stopped = None if verdict is None else (verdict.of(user_id) if user_id is not None else dict(verdict.everyone))
            run, same = confirm(doc, recorded, stopped)
            return launch_document(Choice(run, "confirm", doc["rev"] if doc else 0), self._link), same
        except Exception as e:  # noqa: BLE001 — the bot runs its image
            log_event("bot_hot_confirm_failed", audience="ops", level="error", span="bots.hot",
                      fields={"error": f"{type(e).__name__}: {e}"[:300]})
            same = not isinstance(recorded, dict) or recorded.get("variant") in (None, IMAGE)
            return {"schema": "bot-hot.v1"}, same


_default: Optional[HotBots] = None


def at_boot() -> Optional[HotBots]:
    """Loads the deployment's source once, when the app is created and before it answers health checks. Without
    ``VEXA_BOT_HOT_SOURCE`` hot bots are off: no rollout is read and a launch gets nothing from here. A source that is
    named but cannot be loaded raises, so the service does not start."""
    global _default
    source = port.load_source()
    _default = None if isinstance(source, port.BuiltIn) else HotBots.from_env(source)
    return _default


def default_hot_bots() -> Optional[HotBots]:
    """The deployment's, as ``at_boot`` made it, or None when hot bots are off."""
    return _default
