"""Join control: which @vexa/join bundle, which join_policy and which bot rule each launch runs.

Everything about joining is chosen here, per launch, from ONE document the operator changes without a
deploy — the join rollout (``join-rollout.v1``), kept in the deployment's object store beside the
bundles it names (``<bucket>/join-bundles/rollout.json``; written by ``join-bundle rollout`` in
``core/meetings/modules/join``). meeting-api re-reads it at most every ``ROLLOUT_TTL_S`` seconds.

The document::

    {"schema": "join-rollout.v1", "rev": 7,
     "bundles": {"<version>": {"sha256", "api", "signature", "key_id", "key": "join-bundles/bundles/<sha>.js", …}},
     "default":  {"bundle": "baked" | "<version>", "policy": {...}?, "bots": {...}?},
     "variants": [{"name", "bundle"?, "policy"?, "bots"?, "percent": 0..100,
                   "match": {"test_rooms"?: true, "users"?: [ids], "workspaces"?: [ids],
                             "platforms"?: [...], "everyone"?: true}}],
     "test_rooms": [{"platform", "native_meeting_id"}]}

A launch takes the FIRST variant whose ``match`` admits it and whose ``percent`` bucket it falls in
(a stable hash of variant, person and meeting: the same meeting asked again lands the same way), else
the default. A variant's missing ``bundle``/``policy``/``bots`` is the default's. Rollback is the
operator pointing the default (or a variant's share) back — ``join-bundle rollback``.

What a choice does:

* ``bundle`` → invocation.v1 ``joinBundle`` (with a presigned URL); the bot verifies and runs it, or
  falls back to its baked module and says why (``data.join_bundle``, from the bot).
* ``policy`` → invocation.v1 ``joinPolicy``, checked against the contract's bounds first.
* ``bots``  → which bot joins when the request leaves it to us (``bot_account`` absent/``default``):
  ``{"order": ["own", "company", "guest"], "company_use": "all"|"admins"|"none"}`` — try the person's
  own account, a company account the ``company_use`` rule opens to them, or a guest, in that order.
  A guest is always the last resort. ``company_use`` replaces ``VEXA_COMPANY_BOT_USE`` for this launch.

Every launch's choice is written to ``meetings.data.join_control`` (variant, why, bundle, the policy
it ran, the bot rule and which kind of bot joined), so admitted rate, time to join and failure reasons
compare per variant with a query.

Off unless ``VEXA_JOIN_CONTROL=on``: a bot image that predates invocation.v1 ``joinPolicy`` /
``joinBundle`` refuses an invocation carrying them, so the deployment turns this on with the bot image
that reads them. Off, nothing here runs and spawns are unchanged.

A rollout that cannot be read (store down, malformed) is the built-in default — the baked module, the
deployment's legacy knock env as the policy, and the env bot rule — logged, never a failed spawn.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

log = logging.getLogger(__name__)

PREFIX = "join-bundles/"
ROLLOUT_KEY = PREFIX + "rollout.json"
ROLLOUT_TTL_S = 30.0
PRESIGN_TTL_S = 3600
BOT_KINDS = ("own", "company", "guest")
COMPANY_USE = ("all", "admins", "none")
DEFAULT_BOT_ORDER = ["own", "company", "guest"]


def enabled(env: Optional[dict] = None) -> bool:
    env = os.environ if env is None else env
    return (env.get("VEXA_JOIN_CONTROL") or "").strip().lower() in ("on", "1", "true")


# ── join_policy bounds: the contract's table (invocation.v1/join-policy.bounds.json) ──────────────

def _load_bounds() -> dict:
    rel = Path("meetings") / "contracts" / "invocation.v1" / "join-policy.bounds.json"
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if candidate.is_file():
            return json.loads(candidate.read_text())
    raise FileNotFoundError(f"contract file not found by path: {rel}")


BOUNDS = _load_bounds()


def _field_ok(b: dict, v: Any, knocks: int) -> bool:
    t = b["type"]
    if t == "bool":
        return isinstance(v, bool)
    if t == "int":
        return isinstance(v, int) and not isinstance(v, bool) and b.get("min", -10**18) <= v <= b.get("max", 10**18)
    if t == "int_list":
        if not isinstance(v, list) or len(v) > 20:
            return False
        if not all(isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= b.get("each_max", 10**18) for n in v):
            return False
        if "total_max" in b:
            total = sum((v[min(k, len(v) - 1)] if v else 0) for k in range(max(knocks - 1, 0)))
            if total > b["total_max"]:
                return False
        return True
    return False


def normalize_policy(policy: Any) -> tuple[dict, list[str]]:
    """Keep the fields of ``policy`` that are inside the contract's bounds; name every one dropped.
    The result is a subset (the bot merges it over its defaults), safe for invocation.v1."""
    out: dict = {}
    problems: list[str] = []
    if policy is None:
        return out, problems
    if not isinstance(policy, dict):
        return out, ["policy is not an object"]
    for platform, given in policy.items():
        fields = BOUNDS.get(platform)
        if fields is None:
            problems.append(f"{platform}: unknown platform")
            continue
        if not isinstance(given, dict):
            problems.append(f"{platform}: not an object")
            continue
        knocks = given.get("maxKnocks") if _field_ok(fields.get("maxKnocks", {"type": "-"}), given.get("maxKnocks"), 1) \
            else (fields.get("maxKnocks") or {}).get("default", 1)
        kept = {}
        for k, v in given.items():
            b = fields.get(k)
            if b is None:
                problems.append(f"{platform}.{k}: unknown field")
            elif _field_ok(b, v, knocks):
                kept[k] = v
            else:
                problems.append(f"{platform}.{k}={json.dumps(v)}: out of bounds")
        if kept:
            out[platform] = kept
    return out, problems


def legacy_policy_from_env(env: Optional[dict] = None) -> dict:
    """The deployment's joining env from before join_policy, as a policy: the bot's knock settings
    (VEXA_GOOGLE_*) and the Meet respawn (VEXA_MEET_RESPAWN_*)."""
    env = os.environ if env is None else env
    g: dict = {}
    raw = (env.get("VEXA_GOOGLE_JOIN_MAX_KNOCKS") or "").strip()
    if raw.lstrip("-").isdigit():
        g["maxKnocks"] = int(raw)
    raw = (env.get("VEXA_GOOGLE_REKNOCK_BACKOFF_MS") or "").strip()
    if raw:
        try:
            g["reknockBackoffMs"] = [int(x.strip()) for x in raw.split(",")]
        except ValueError:
            pass
    raw = (env.get("VEXA_GOOGLE_REKNOCK_WIPE") or "").strip().lower()
    if raw:
        g["reknockWipe"] = raw in ("1", "true")
    from ..lifecycle.meet_respawn import env_policy

    g.update(env_policy(env))
    return {"google_meet": g} if g else {}


def normalize_bots(rule: Any) -> tuple[Optional[dict], list[str]]:
    if rule is None:
        return None, []
    if not isinstance(rule, dict):
        return None, ["bot rule is not an object"]
    out: dict = {}
    problems: list[str] = []
    order = rule.get("order")
    if order is not None:
        if isinstance(order, list) and order and all(o in BOT_KINDS for o in order) and len(set(order)) == len(order):
            out["order"] = list(order)
        else:
            problems.append(f"order {order!r}: a list of distinct {'|'.join(BOT_KINDS)}")
    cu = rule.get("company_use")
    if cu is not None:
        if cu in COMPANY_USE:
            out["company_use"] = cu
        else:
            problems.append(f"company_use {cu!r}")
    return out, problems


# ── the choice ─────────────────────────────────────────────────────────────────────────────────

@dataclass
class Choice:
    variant: str
    reason: str                     # "test_room" | "user" | "workspace" | "everyone" | "default" | "no_rollout"
    bundle: str                     # "baked" or a bundle version
    bundle_entry: Optional[dict]    # the rollout's bundles[<version>] entry
    policy: dict                    # what goes in invocation.v1 joinPolicy (may be empty)
    bots: dict                      # {"order": [...], "company_use": ...}
    rollout_rev: Optional[int]
    problems: list = field(default_factory=list)
    bot_kind: Optional[str] = None  # "own" | "company" | "guest", once the account is resolved

    def record(self) -> dict:
        """``meetings.data.join_control``."""
        rec = {
            "variant": self.variant, "reason": self.reason, "rollout_rev": self.rollout_rev,
            "bundle": ({"version": self.bundle, "sha256": self.bundle_entry.get("sha256")}
                       if self.bundle_entry else {"version": "baked"}),
            "policy": self.policy,
            "policy_sha256": hashlib.sha256(json.dumps(self.policy, sort_keys=True).encode()).hexdigest()[:16],
            "bots": self.bots,
        }
        if self.bot_kind:
            rec["bot_kind"] = self.bot_kind
        if self.problems:
            rec["problems"] = list(self.problems)[:20]
        return rec


def _bucket(name: str, user_id: int, platform: str, native_meeting_id: str) -> int:
    h = hashlib.sha256(f"{name}|{user_id}|{platform}|{native_meeting_id}".encode()).digest()
    return int.from_bytes(h[:4], "big") % 100


def _match(variant: dict, doc: dict, *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str]) -> Optional[str]:
    m = variant.get("match") or {}
    if m.get("platforms") and platform not in m["platforms"]:
        return None
    if m.get("test_rooms") and any(r.get("platform") == platform and r.get("native_meeting_id") == native_meeting_id
                                   for r in doc.get("test_rooms") or []):
        return "test_room"
    if user_id in [int(u) for u in m.get("users") or [] if str(u).lstrip("-").isdigit()]:
        return "user"
    if workspace_id and workspace_id in (m.get("workspaces") or []):
        return "workspace"
    if m.get("everyone"):
        return "everyone"
    return None


def choose(doc: Optional[dict], *, user_id: int, platform: str, native_meeting_id: str,
           workspace_id: Optional[str] = None, env: Optional[dict] = None) -> Choice:
    """The launch's choice from rollout document ``doc`` (None: the built-in default)."""
    env = os.environ if env is None else env
    env_bots = {"order": list(DEFAULT_BOT_ORDER),
                "company_use": ((env.get("VEXA_COMPANY_BOT_USE") or "").strip().lower()
                                if (env.get("VEXA_COMPANY_BOT_USE") or "").strip().lower() in COMPANY_USE else "admins")}
    legacy = legacy_policy_from_env(env)
    if not doc:
        policy, problems = normalize_policy(legacy)
        return Choice("default", "no_rollout", "baked", None, policy, env_bots, None, problems)
    default = doc.get("default") or {}
    picked, reason = None, "default"
    for v in doc.get("variants") or []:
        why = _match(v, doc, user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
                     workspace_id=workspace_id)
        if why and _bucket(str(v.get("name")), user_id, platform, native_meeting_id) < int(v.get("percent") or 0):
            picked, reason = v, why
            break
    src = picked or default
    problems: list = []
    bundle = src.get("bundle", default.get("bundle")) or "baked"
    entry = (doc.get("bundles") or {}).get(bundle) if bundle != "baked" else None
    if bundle != "baked" and not entry:
        problems.append(f"bundle {bundle} is not in the rollout's bundles; running baked")
        bundle = "baked"
    raw_policy = src["policy"] if src.get("policy") is not None else (default.get("policy") if default.get("policy") is not None else legacy)
    policy, p1 = normalize_policy(raw_policy)
    raw_bots = src["bots"] if src.get("bots") is not None else default.get("bots")
    bots, p2 = normalize_bots(raw_bots)
    problems += p1 + p2
    return Choice(picked["name"] if picked else "default", reason, bundle, entry, policy,
                  {**env_bots, **(bots or {})}, doc.get("rev"), problems)


def _minio_endpoint_url() -> Optional[str]:
    endpoint = os.getenv("MINIO_ENDPOINT")
    if not endpoint:
        return None
    if endpoint.startswith(("http://", "https://")):
        return endpoint
    return ("https" if os.getenv("MINIO_SECURE", "false").lower() == "true" else "http") + "://" + endpoint


# ── the store ──────────────────────────────────────────────────────────────────────────────────

class JoinControl:
    """Reads the rollout document (cached) and presigns bundle URLs, over the recordings bucket."""

    def __init__(self, *, bucket: str, endpoint_url: Optional[str], access_key: Optional[str],
                 secret_key: Optional[str], presign_endpoint_url: Optional[str] = None,
                 reader: Optional[Callable[[str], Optional[bytes]]] = None,
                 presign: Optional[Callable[[str], str]] = None,
                 clock: Callable[[], float] = time.monotonic, ttl_s: float = ROLLOUT_TTL_S):
        self.bucket = bucket
        self._endpoint = endpoint_url
        self._presign_endpoint = presign_endpoint_url or endpoint_url
        self._ak, self._sk = access_key, secret_key
        self._reader = reader
        self._presign = presign
        self._clock = clock
        self._ttl = ttl_s
        self._cached: Optional[tuple[float, Optional[dict]]] = None
        self._clients: dict = {}

    @classmethod
    def from_env(cls) -> "JoinControl":
        return cls(
            bucket=os.getenv("JOIN_BUNDLE_BUCKET") or os.getenv("MINIO_BUCKET") or os.getenv("RECORDING_BUCKET") or "vexa",
            # the same store meeting-api writes recordings to (S3_ENDPOINT, else MINIO_ENDPOINT/MINIO_SECURE)
            endpoint_url=os.getenv("S3_ENDPOINT") or _minio_endpoint_url(),
            access_key=os.getenv("S3_ACCESS_KEY") or os.getenv("MINIO_ACCESS_KEY"),
            secret_key=os.getenv("S3_SECRET_KEY") or os.getenv("MINIO_SECRET_KEY"),
            # the address the BOT reaches the store at, when it differs from meeting-api's
            presign_endpoint_url=os.getenv("VEXA_JOIN_BUNDLE_S3_ENDPOINT") or None,
        )

    def _client(self, endpoint: Optional[str]):
        if endpoint not in self._clients:
            import boto3
            from botocore.config import Config

            self._clients[endpoint] = boto3.client(
                "s3", endpoint_url=endpoint, aws_access_key_id=self._ak, aws_secret_access_key=self._sk,
                config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))
        return self._clients[endpoint]

    def _read(self, key: str) -> Optional[bytes]:
        if self._reader is not None:
            return self._reader(key)
        try:
            return self._client(self._endpoint).get_object(Bucket=self.bucket, Key=key)["Body"].read()
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "response", {}).get("Error", {}).get("Code") if hasattr(e, "response") else None
            if code in ("NoSuchKey", "404"):
                return None
            raise

    def rollout(self) -> Optional[dict]:
        now = self._clock()
        if self._cached and self._cached[0] > now:
            return self._cached[1]
        try:
            raw = self._read(ROLLOUT_KEY)
            doc = json.loads(raw) if raw else None
            if doc is not None and doc.get("schema") != "join-rollout.v1":
                raise ValueError(f"schema {doc.get('schema')!r}")
        except Exception as e:  # noqa: BLE001 — the built-in default, never a failed spawn
            log.warning("join_control: rollout unreadable (%s: %s); the built-in default runs", type(e).__name__, e)
            doc = None
        self._cached = (now + self._ttl, doc)
        return doc

    async def choose(self, **kw) -> Choice:
        import asyncio

        doc = await asyncio.to_thread(self.rollout)
        return choose(doc, **kw)

    def bundle_spec(self, choice: Choice) -> Optional[dict]:
        """invocation.v1 ``joinBundle`` for the choice, or None (baked)."""
        e = choice.bundle_entry
        if not e:
            return None
        url = (self._presign(e["key"]) if self._presign is not None
               else self._client(self._presign_endpoint).generate_presigned_url(
                   "get_object", Params={"Bucket": self.bucket, "Key": e["key"]}, ExpiresIn=PRESIGN_TTL_S))
        return {"version": choice.bundle, "sha256": e["sha256"], "url": url, "signature": e["signature"],
                "keyId": e["key_id"], "api": int(e["api"])}


_default: Optional[JoinControl] = None


def default_control() -> Optional[JoinControl]:
    """The deployment's JoinControl, or None when join control is off."""
    global _default
    if not enabled():
        return None
    if _default is None:
        _default = JoinControl.from_env()
    return _default
