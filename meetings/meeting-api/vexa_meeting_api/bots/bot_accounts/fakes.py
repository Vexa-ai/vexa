"""Stand-ins for every port, so bot accounts run alone: no store of accounts, Redis, identity or workload."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.bot_accounts.company_policy import NO_ROLES
from vexa_meeting_api.bots.bot_accounts.errors import (
    BrokerConflict,
    BrokerError,
    BrokerNotFound,
    BrokerPreconditionFailed,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class FakeBroker:
    """An in-memory ``BrokerClient`` with the broker's semantics. ``calls`` records ``(action, actor)``;
    ``fail=True`` makes every call a ``BrokerError``."""

    def __init__(self, *, fail: bool = False):
        self.servers: dict[int, dict] = {}               # user id -> their LiveKit server
        self.accounts: dict[str, dict] = {}
        self.files: dict[str, list[tuple[str, bytes]]] = {}
        self.calls: list[tuple[str, str]] = []
        self.fail = fail
        self.chosen: dict[str, dict[str, str]] = {}      # owner -> {platform: account id}, the broker's default map

    async def defaults(self, owner, *, actor):
        self._check("defaults", actor)
        return dict(self.chosen.get(owner) or {})

    async def set_default(self, owner, platform, account_id, *, actor, if_id=None):
        self._check("set_default", actor)
        mine = dict(self.chosen.get(owner) or {})
        if account_id:
            mine[platform] = account_id
        elif if_id is None or mine.get(platform) == if_id:
            mine.pop(platform, None)
        self.chosen[owner] = mine
        return dict(mine)

    async def livekit_server(self, user_id, action, **fields):
        self._check(f"livekit_{action}", f"user:{user_id}")
        if action == "save":
            self.servers[user_id] = dict(fields)
        elif action == "delete":
            self.servers.pop(user_id, None)
        kept = self.servers.get(user_id)
        if kept is None:
            return None, None
        shown = {"url": kept["url"], "api_key": kept["api_key"], "saved_at": _now_iso()}
        return shown, f"token-for-{fields['room']}" if action == "listen" else None

    def _check(self, action: str, actor: str) -> None:
        self.calls.append((action, actor))
        if self.fail:
            raise BrokerError("the bot-account store could not be reached (fake)")

    def seed(self, account: dict, files: Optional[list[tuple[str, bytes]]] = None) -> dict:
        now = _now_iso()
        row = {"state": "ok", "verified_at": now, "created_at": now, "updated_at": now,
               "created_by": "user:1", **account}
        self.accounts[row["id"]] = row
        self.files[row["id"]] = list(files or [])
        return dict(row)

    async def list(self, owners, *, actor):
        self._check("list", actor)
        return [dict(a) for a in self.accounts.values() if a["owner"] in owners]

    async def get(self, account_id, *, actor):
        self._check("get", actor)
        if account_id not in self.accounts:
            raise BrokerNotFound("no such bot account")
        return dict(self.accounts[account_id]), list(self.files.get(account_id, []))

    async def put(self, account_id, *, account, files, actor, if_verified_at=None):
        self._check("put", actor)
        now = _now_iso()
        cur = self.accounts.get(account_id)
        if cur is not None and (cur["owner"] != account["owner"] or cur["platform"] != account["platform"]):
            raise BrokerConflict("the bot account's owner or platform differs")
        if if_verified_at is not None and (
                cur is None or cur.get("state") != "ok" or cur.get("verified_at") != if_verified_at):
            raise BrokerPreconditionFailed("the bot account was signed in again or signed out since this bot started")
        if cur is not None:
            row = {**cur, "display_name": account["display_name"], "state": "ok",
                   "verified_at": if_verified_at or now, "updated_at": now}
        else:
            row = {"id": account_id, "owner": account["owner"], "platform": account["platform"],
                   "display_name": account["display_name"], "state": "ok", "verified_at": now,
                   "created_at": now, "created_by": account["created_by"], "updated_at": now}
        self.accounts[account_id] = row
        self.files[account_id] = list(files)
        return dict(row)

    async def state(self, account_id, state, *, actor):
        self._check("state", actor)
        if account_id not in self.accounts:
            raise BrokerNotFound("no such bot account")
        now = _now_iso()
        row = {**self.accounts[account_id], "state": state, "updated_at": now}
        if state == "ok":
            row["verified_at"] = now
        self.accounts[account_id] = row
        return dict(row)

    async def delete(self, account_id, *, actor):
        self._check("delete", actor)
        self.files.pop(account_id, None)
        row = self.accounts.pop(account_id, None)
        return dict(row) if row else None


class InMemorySessionStore:
    """``SessionStore`` in a dict — the default of an app that keeps no accounts. TTLs are kept and
    honoured on read against ``clock``."""

    def __init__(self, clock=time.time):
        self._clock = clock
        self._kv: dict[tuple, tuple[float, str]] = {}
        self._index: dict[str, float] = {}
        self._opens: dict[int, list[float]] = {}

    def _get(self, key):
        hit = self._kv.get(key)
        if hit is None or hit[0] <= self._clock():
            self._kv.pop(key, None)
            return None
        return hit[1]

    async def save(self, kind, record_id, record, *, ttl_s):
        self._kv[(kind, record_id)] = (self._clock() + ttl_s, json.dumps(record))

    async def load(self, kind, record_id):
        raw = self._get((kind, record_id))
        return json.loads(raw) if raw else None

    async def claim_user(self, user_id, session_id, *, ttl_s):
        key = ("user", int(user_id))
        cur = self._get(key)
        if cur is not None:
            return cur
        self._kv[key] = (self._clock() + ttl_s, session_id)
        return None

    async def release_user(self, user_id, session_id):
        key = ("user", int(user_id))
        if self._get(key) == session_id:
            self._kv.pop(key, None)

    async def holder(self, user_id):
        return self._get(("user", int(user_id)))

    async def index(self, member, expires_at):
        self._index[member] = float(expires_at)

    async def expired(self, now):
        return [m for m, at in self._index.items() if at <= now]

    async def unindex(self, member):
        self._index.pop(member, None)

    async def admit(self, member, expires_at, *, cap):
        if int(cap) > 0 and member not in self._index and len(self._index) >= int(cap):
            return False
        self._index[member] = float(expires_at)
        return True

    async def rate_hit(self, user_id, now, *, window_s, limit):
        recent = [t for t in self._opens.get(int(user_id), []) if t > float(now) - window_s]
        if len(recent) >= int(limit):
            self._opens[int(user_id)] = recent
            return False
        self._opens[int(user_id)] = recent + [float(now)]
        return True

    async def lock(self, key, *, ttl_s):
        k = ("lock", key)
        if self._get(k) is not None:
            return None
        token = secrets.token_hex(16)
        self._kv[k] = (self._clock() + ttl_s, token)
        return token

    async def unlock(self, key, token):
        k = ("lock", key)
        if self._get(k) == token:
            self._kv.pop(k, None)

    async def put_ticket(self, ticket_hash, record, *, ttl_s):
        self._kv[("ticket", ticket_hash)] = (self._clock() + ttl_s, json.dumps(record))

    async def take_ticket(self, ticket_hash):
        k = ("ticket", ticket_hash)
        raw = self._get(k)
        self._kv.pop(k, None)
        return json.loads(raw) if raw else None


class FakeAdminOracle:
    """``AdminOracle`` from a dict ``{user_id: {"is_admin": .., "admin_account": ..}}``."""

    def __init__(self, roles: Optional[dict] = None):
        self._roles = dict(roles or {})

    async def roles(self, user_id: int) -> dict:
        return {**NO_ROLES, **self._roles.get(int(user_id), {})}


class FakeVncUpstream:
    """``VncUpstream`` for tests: ``files`` maps URL → (status, content-type, body); ``ready`` is what
    ``probe`` answers; ``connect`` returns an echo socket that also records what it was sent."""

    def __init__(self, files: Optional[dict] = None, *, ready: bool = True,
                 greeting: bytes = b"RFB 003.008\n"):
        self.files = dict(files or {})
        self.ready = ready
        self.greeting = greeting
        self.fetched: list[str] = []
        self.connected: list[str] = []
        self.sockets: list["FakeUpstreamSocket"] = []

    async def fetch(self, url):
        self.fetched.append(url)
        return self.files.get(url, (404, "text/plain", b"not found"))

    async def probe(self, url):
        return self.ready

    async def connect(self, url, *, subprotocols):
        self.connected.append(url)
        sock = FakeUpstreamSocket(self.greeting)
        self.sockets.append(sock)
        return sock, (subprotocols[0] if subprotocols else None)


class FakeUpstreamSocket:
    def __init__(self, greeting: bytes):
        self._queue: "asyncio.Queue" = asyncio.Queue()
        self._queue.put_nowait(greeting)
        self.sent: list = []
        self.closed = False

    async def send(self, data):
        self.sent.append(data)
        await self._queue.put(b"echo:" + (data if isinstance(data, bytes) else data.encode()))

    async def recv(self):
        item = await self._queue.get()
        if item is None:
            raise ConnectionError("closed")
        return item

    async def close(self):
        self.closed = True
        await self._queue.put(None)
