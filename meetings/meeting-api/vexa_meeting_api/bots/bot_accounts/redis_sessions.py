"""SessionStore in Redis: open browsers as short-lived keys shared by every replica."""
from __future__ import annotations

import json
import secrets
from typing import Any, Optional

SESSION_PREFIX = "botsession:"          # one sign-in session
CHECK_PREFIX = "botcheck:"              # one check
USER_PREFIX = "botsession:user:"        # the one browser a person holds open (SET NX)
OPEN_INDEX = "botsessions:open"         # sorted set by expiry: the reaper's list and the deployment's count
RATE_PREFIX = "botsession:opens:"       # sorted set of one person's opens by time
LOCK_PREFIX = "botaccount:savelock:"    # the count-and-save lock of a new account (SET NX EX)
TICKET_PREFIX = "botsession:ticket:"    # a view ticket by its SHA-256, taken with GETDEL


def _text(v: Any) -> Optional[str]:
    if v is None:
        return None
    return v.decode() if isinstance(v, (bytes, bytearray)) else str(v)


def _key(kind: str, record_id: str) -> str:
    return (SESSION_PREFIX if kind == "session" else CHECK_PREFIX) + record_id


class RedisSessionStore:
    """``SessionStore`` over a ``redis.asyncio`` client (``decode_responses`` either way)."""

    def __init__(self, redis: Any):
        self._r = redis

    async def save(self, kind, record_id, record, *, ttl_s):
        await self._r.set(_key(kind, record_id), json.dumps(record), ex=max(1, int(ttl_s)))

    async def load(self, kind, record_id):
        raw = _text(await self._r.get(_key(kind, record_id)))
        if not raw:
            return None
        try:
            out = json.loads(raw)
        except ValueError:
            return None
        return out if isinstance(out, dict) else None

    async def claim_user(self, user_id, session_id, *, ttl_s):
        key = f"{USER_PREFIX}{int(user_id)}"
        if await self._r.set(key, session_id, nx=True, ex=max(1, int(ttl_s))):
            return None
        return _text(await self._r.get(key))

    async def release_user(self, user_id, session_id):
        key = f"{USER_PREFIX}{int(user_id)}"
        if _text(await self._r.get(key)) == session_id:
            await self._r.delete(key)

    async def holder(self, user_id):
        return _text(await self._r.get(f"{USER_PREFIX}{int(user_id)}"))

    async def index(self, member, expires_at):
        await self._r.zadd(OPEN_INDEX, {member: float(expires_at)})

    async def expired(self, now):
        return [_text(m) for m in await self._r.zrangebyscore(OPEN_INDEX, "-inf", float(now))]

    async def unindex(self, member):
        await self._r.zrem(OPEN_INDEX, member)

    async def admit(self, member, expires_at, *, cap):
        """Index ``member`` only while the deployment holds fewer than ``cap`` open sessions and checks.
        Add first, then count: two replicas racing for the last place may both be refused, never both
        admitted, so the cap holds across every meeting-api replica sharing this Redis."""
        await self._r.zadd(OPEN_INDEX, {member: float(expires_at)})
        if int(cap) > 0 and int(await self._r.zcard(OPEN_INDEX)) > int(cap):
            await self._r.zrem(OPEN_INDEX, member)
            return False
        return True

    async def rate_hit(self, user_id, now, *, window_s, limit):
        """Count one open for ``user_id`` unless it already made ``limit`` in the last ``window_s``."""
        key = f"{RATE_PREFIX}{int(user_id)}"
        await self._r.zremrangebyscore(key, "-inf", float(now) - window_s)
        member = f"{float(now):.6f}:{secrets.token_hex(4)}"
        await self._r.zadd(key, {member: float(now)})
        await self._r.expire(key, max(1, int(window_s)))
        if int(await self._r.zcard(key)) > int(limit):
            await self._r.zrem(key, member)
            return False
        return True

    async def lock(self, key, *, ttl_s):
        """A token when ``key``'s lock was free (held at most ``ttl_s``), else ``None``."""
        token = secrets.token_hex(16)
        if await self._r.set(f"{LOCK_PREFIX}{key}", token, nx=True, ex=max(1, int(ttl_s))):
            return token
        return None

    async def unlock(self, key, token):
        k = f"{LOCK_PREFIX}{key}"
        if _text(await self._r.get(k)) == token:
            await self._r.delete(k)

    async def put_ticket(self, ticket_hash, record, *, ttl_s):
        await self._r.set(f"{TICKET_PREFIX}{ticket_hash}", json.dumps(record), ex=max(1, int(ttl_s)))

    async def take_ticket(self, ticket_hash):
        """The ticket's record, removed in the same step (GETDEL): a second take answers None."""
        raw = _text(await self._r.getdel(f"{TICKET_PREFIX}{ticket_hash}"))
        if not raw:
            return None
        try:
            out = json.loads(raw)
        except ValueError:
            return None
        return out if isinstance(out, dict) else None
