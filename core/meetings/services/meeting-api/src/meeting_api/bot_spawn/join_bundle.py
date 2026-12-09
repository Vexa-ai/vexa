"""Which join module a new bot runs: the one baked into its image, or a signed join bundle.

A join bundle is ``@vexa/join`` built into one signed file and published to the deployment's
object store next to a rollout document (``core/meetings/modules/join/scripts/join-bundle.mjs``).
This module reads that document and, on every spawn, picks the bundle for that bot:

* ``rules`` in order, the first that matches wins. A rule may filter ``platforms``, name the
  ``match.rooms`` (native meeting ids — our own test rooms), ``match.users`` (user ids) and
  ``match.workspaces`` it applies to (any one is enough), and take ``percent`` of what it matches
  (default 100). The percentage is a stable hash of the rule name and the meeting room
  (``platform:native_meeting_id``), or of the user id with ``by: "user"``: the same room stays in
  the same arm across respawns and continued meetings, and two rules split independently.
* else ``default``; else the image's own join.

A rule or default whose ``bundle`` is null pins its bots to the image's join (an A/B control arm, or
a rollback). The document lives at ``<prefix>rollout.json`` in the bucket meeting-api already writes
recordings to (``MINIO_BUCKET``); ``VEXA_JOIN_BUNDLE_PREFIX`` turns the feature on. It is re-read at
most every ``RULE_TTL_S`` seconds, so a rule change or a rollback reaches new spawns without a
deploy. An unreadable document keeps the last one read (none read yet: the image's join), and a
malformed rule is skipped: selection never fails a spawn.

The bot gets ``joinBundle`` (invocation.v1) with a short-lived presigned URL; it checks the hash and
the signature itself against a key baked into its image, so neither this service nor the bucket can
make a bot run code that was not signed. The pick is stored at ``meeting.data.join_bundle_selection``;
what the bot actually ran arrives on its lifecycle events and is stored at ``meeting.data.join_bundle``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional

from ..obs import log_event

PREFIX_ENV = "VEXA_JOIN_BUNDLE_PREFIX"
ROLLOUT_SCHEMA = "join-rollout.v1"
#: How stale a rollout document may be when a spawn reads it.
RULE_TTL_S = 10.0
#: How long the bot's download URL stays valid; a bot fetches it within seconds of starting.
URL_TTL_S = 900
#: The platforms whose bot drives a page through the join module.
JOIN_PLATFORMS = frozenset({"google_meet", "teams", "zoom", "jitsi"})

_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_RULE_NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


@dataclass(frozen=True)
class SpawnContext:
    platform: str
    native_meeting_id: str
    user_id: int
    workspace_id: Optional[str] = None


@dataclass(frozen=True)
class Selection:
    """The pick for one spawn. ``pointer`` is None for the image's own join."""

    pointer: Optional[dict]
    rule: Optional[str]
    revision: Optional[int]

    def record(self) -> dict:
        """``meeting.data.join_bundle_selection``."""
        return {
            "bundle": self.pointer["id"] if self.pointer else None,
            "rule": self.rule,
            "revision": self.revision,
        }


def _valid_pointer(p: Any, prefix: str) -> bool:
    return (
        isinstance(p, Mapping)
        and isinstance(p.get("id"), str) and bool(_HEX16.match(p["id"]))
        and isinstance(p.get("sha256"), str) and bool(_HEX64.match(p["sha256"]))
        and p["id"] == p["sha256"][:16]
        and isinstance(p.get("sig"), str) and bool(p["sig"])
        and p.get("key") == f"{prefix}{p['sha256']}.js"
    )


def arm_bucket(rule_name: str, key: str) -> int:
    """0–99, stable for (rule, key)."""
    digest = hashlib.sha256(f"{rule_name}:{key}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def _rule_matches(rule: Mapping[str, Any], ctx: SpawnContext) -> bool:
    platforms = rule.get("platforms")
    if platforms and ctx.platform not in platforms:
        return False
    match = rule.get("match") or {}
    if match:
        hit = (
            ctx.native_meeting_id in (match.get("rooms") or [])
            or ctx.user_id in (match.get("users") or [])
            or (ctx.workspace_id is not None and ctx.workspace_id in (match.get("workspaces") or []))
        )
        if not hit:
            return False
    percent = rule.get("percent", 100)
    if not isinstance(percent, int) or not 0 <= percent <= 100:
        return False
    key = str(ctx.user_id) if rule.get("by") == "user" else f"{ctx.platform}:{ctx.native_meeting_id}"
    return arm_bucket(rule["name"], key) < percent


def select(doc: Optional[Mapping[str, Any]], ctx: SpawnContext, *, prefix: str) -> Selection:
    """The bundle ``doc`` gives this spawn. Total: a malformed rule is skipped, never raised."""
    if not doc or ctx.platform not in JOIN_PLATFORMS:
        return Selection(pointer=None, rule=None, revision=None)
    revision = doc.get("revision") if isinstance(doc.get("revision"), int) else None
    for rule in doc.get("rules") or []:
        if not isinstance(rule, Mapping) or not isinstance(rule.get("name"), str) or not _RULE_NAME.match(rule["name"]):
            continue
        bundle = rule.get("bundle")
        if bundle is not None and not _valid_pointer(bundle, prefix):
            continue
        if _rule_matches(rule, ctx):
            return Selection(pointer=dict(bundle) if bundle else None, rule=rule["name"], revision=revision)
    default = doc.get("default")
    if default is not None and _valid_pointer(default, prefix):
        return Selection(pointer=dict(default), rule="default", revision=revision)
    return Selection(pointer=None, rule=None, revision=revision)


class JoinBundleSelector:
    """Reads the rollout document through ``read`` (bytes, or None when there is none) and hands
    out bundles with URLs from ``presign``."""

    def __init__(
        self,
        *,
        prefix: str,
        read: Callable[[str], Awaitable[Optional[bytes]]],
        presign: Callable[[str, int], str],
        clock: Callable[[], float] = time.monotonic,
        ttl_s: float = RULE_TTL_S,
    ):
        self.prefix = prefix
        self._read = read
        self._presign = presign
        self._clock = clock
        self._ttl = ttl_s
        self._doc: Optional[dict] = None
        self._read_at: Optional[float] = None
        self._lock = asyncio.Lock()

    async def _current(self) -> Optional[dict]:
        if self._read_at is not None and self._clock() - self._read_at < self._ttl:
            return self._doc
        async with self._lock:
            if self._read_at is not None and self._clock() - self._read_at < self._ttl:
                return self._doc
            key = f"{self.prefix}rollout.json"
            try:
                raw = await self._read(key)
                doc = json.loads(raw) if raw else None
                if doc is not None and (not isinstance(doc, dict) or doc.get("schema") != ROLLOUT_SCHEMA):
                    raise ValueError(f"{key} is not a {ROLLOUT_SCHEMA} document")
                self._doc = doc
            except Exception as e:  # noqa: BLE001 — the last document read stands; a spawn never fails on this
                log_event("join_bundle_rollout_unreadable", audience="system", level="warning",
                          span="bots.create", fields={"key": key, "error": f"{type(e).__name__}: {e}"[:300],
                                                      "kept_revision": (self._doc or {}).get("revision")})
            self._read_at = self._clock()
            return self._doc

    async def pick(self, ctx: SpawnContext) -> tuple[Optional[dict], Selection]:
        """``(invocation.v1 joinBundle or None, the selection)``."""
        selection = select(await self._current(), ctx, prefix=self.prefix)
        if selection.pointer is None:
            return None, selection
        p = selection.pointer
        try:
            url = self._presign(p["key"], URL_TTL_S)
        except Exception as e:  # noqa: BLE001 — no URL, no bundle: the image's join
            log_event("join_bundle_presign_failed", audience="system", level="warning", span="bots.create",
                      fields={"bundle": p["id"], "error": f"{type(e).__name__}: {e}"[:300]})
            return None, Selection(pointer=None, rule=f"{selection.rule} (presign failed)", revision=selection.revision)
        return {"id": p["id"], "url": url, "sha256": p["sha256"], "sig": p["sig"]}, selection


_selector: Optional[JoinBundleSelector] = None


def configure(selector: Optional[JoinBundleSelector]) -> None:
    """Install the process's selector (the boot does, from the environment); None turns bundles off."""
    global _selector
    _selector = selector


def active() -> Optional[JoinBundleSelector]:
    return _selector


def selector_from_env(storage: Any, env: "Mapping[str, str] | None" = None) -> Optional[JoinBundleSelector]:
    """The selector over ``storage`` (recordings.adapters.S3Storage) when ``VEXA_JOIN_BUNDLE_PREFIX``
    is set, else None. The prefix ends in ``/`` and names no parent directory."""
    env = os.environ if env is None else env
    prefix = (env.get(PREFIX_ENV) or "").strip()
    if not prefix:
        return None
    if not prefix.endswith("/") or prefix.startswith("/") or ".." in prefix.split("/"):
        raise ValueError(f"{PREFIX_ENV}={prefix!r}: a bucket prefix such as 'join-bundles/'")

    async def read(key: str) -> Optional[bytes]:
        try:
            return await storage.get(key)
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "response", {}).get("Error", {}).get("Code") if hasattr(e, "response") else None
            if code in ("NoSuchKey", "404", "NotFound"):
                return None
            raise

    return JoinBundleSelector(prefix=prefix, read=read, presign=storage.presign_get)
