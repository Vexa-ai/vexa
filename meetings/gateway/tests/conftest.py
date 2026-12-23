"""Injected in-process fakes for the gateway package's own unit tests.

The gateway package must NOT import the conformance harness (import direction is one-way:
conformance → gateway). So these focused fakes live HERE, satisfying the ``ports.py``
Protocols structurally, to prove ``create_app`` in isolation: a fake admin-api authorizer, a
fake downstream that echoes a recorded reply, and a tiny in-process redis pub/sub.
"""
from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from typing import Optional

import pytest

from vexa_gateway import CARRIED_DOMAINS

# fastapi-guard: keep it installed (so the integration is exercised) but in-memory and with
# rate limiting off, so the unit suite never depends on Redis and guard can never throttle/
# block a unit-test request. GUARD_WS_ENABLED is left unset (default false) so the WS path
# is unchanged for the existing multiplex suite.
os.environ.setdefault("GUARD_ENABLED", "true")
os.environ.setdefault("GUARD_ENABLE_REDIS", "false")
os.environ.setdefault("GUARD_RATE_LIMIT_RPM", "0")

# ── WHICH PROFILE IS THIS BUILD? ────────────────────────────────────────────────────────────────
#
# The edge fronts the domains this BUILD carries a route manifest for, and not every build carries
# five: the open-core product is generated without the agent surface, so `core/agent/routes.v1.json`
# is not on disk there and the edge fronts four. `gateway.CARRIED_DOMAINS` is that fact, read from
# the same assembly the app itself is built from.
#
# Tests that assert the AGENT half of the edge are marked `needs_agent`. In a build that ships it
# they run exactly as they always have; in a build that does not, pytest reports them SKIPPED and
# prints the reason. That distinction is the whole point of the marker: an assertion about a surface
# this build does not have must be visibly absent, never quietly true. Assertions that are still
# meaningful without the agent domain are NOT marked — they derive their expectation from
# `CARRIED_DOMAINS` instead, and keep asserting an exact table.
AGENT_CARRIED = "agent" in CARRIED_DOMAINS
needs_agent = pytest.mark.skipif(
    not AGENT_CARRIED,
    reason="this build ships no core/agent/routes.v1.json, so the edge fronts four domains and "
           "there is no /agent surface to assert (gateway.CARRIED_DOMAINS)",
)

VALID_KEY = "vxa_test_unit_key"
VALID_USER = {"user_id": 7, "scopes": ["bot", "tx", "browser"], "max_concurrent": 3, "email": "u@example.com"}

# gateway-identity.v1: one Ed25519 keypair per test session. The gateway signs with SIGNING_KEY; the
# services behind it verify with VERIFY_KEY (its public half) and nothing else.
from vexa_gateway.admission import identity_token as _identity_token  # noqa: E402

SIGNING_KEY = _identity_token.generate_signing_key()
VERIFY_KEY = SIGNING_KEY.public_key()


class FakeAuthorizer:
    """Satisfies ``ports.Authorizer``: resolve a single valid key, authorize a fixed subscribe."""

    def __init__(self, user: Optional[dict] = None, valid_key: str = VALID_KEY,
                 auth_map: Optional[dict] = None):
        self._user = dict(user or VALID_USER)
        self._valid_key = valid_key
        # (platform, native_meeting_id) → {"meeting_id", "user_id"}
        self._auth_map = auth_map or {}

    async def resolve(self, api_key: str) -> Optional[dict]:
        if api_key == self._valid_key:
            return dict(self._user)
        return None

    async def authorize_subscribe(self, api_key: str, meetings: list) -> dict:
        authorized, errors = [], []
        for m in meetings:
            key = (m.get("platform"), m.get("native_meeting_id"))
            info = self._auth_map.get(key)
            if info:
                authorized.append({"platform": key[0], "native_id": key[1],
                                   "user_id": info["user_id"], "meeting_id": info["meeting_id"]})
            else:
                errors.append(f"{key} not authorized")
        return {"authorized": authorized, "errors": errors}


class _Resp:
    def __init__(self, status_code: int, content: bytes, headers: dict):
        self.status_code = status_code
        self.content = content
        self.headers = headers


class FakeDownstream:
    """Satisfies ``ports.DownstreamClient``: records the last forward and returns a canned reply."""

    def __init__(self, status_code: int = 200, body: Optional[dict] = None,
                 content_type: str = "application/json",
                 stream_chunks: Optional[list] = None,
                 extra_headers: Optional[dict] = None):
        self.status_code = status_code
        self._body = body if body is not None else {"ok": True}
        self._content_type = content_type
        # extra downstream response headers (e.g. Content-Range/Accept-Ranges on a 206)
        self._extra_headers = extra_headers or {}
        # canned SSE frames for the streaming (agent chat) path
        self._stream_chunks = stream_chunks if stream_chunks is not None else [
            b'data: {"type":"token","text":"hi"}\n\n',
            b'data: {"type":"done"}\n\n',
        ]
        self.last: Optional[dict] = None

    async def request(self, method, url, *, headers=None, params=None, content=None, timeout=None):
        self.last = {"method": method, "url": url, "headers": headers or {},
                     "params": params, "content": content, "timeout": timeout}
        return _Resp(self.status_code, json.dumps(self._body).encode(),
                     {"content-type": self._content_type, **self._extra_headers})

    async def stream(self, method, url, *, headers=None, params=None, content=None):
        self.last = {"method": method, "url": url, "headers": headers or {},
                     "params": params, "content": content}
        for chunk in self._stream_chunks:
            yield chunk

    @asynccontextmanager
    async def open_stream(self, method, url, *, headers=None, params=None, content=None, timeout=None):
        """The head-aware streaming forward (``ports.StreamedResponse``): status + headers first,
        then the canned chunks. Used by the relay leg (MCP), where the upstream's own verdict must
        reach the caller instead of a gateway-minted envelope."""
        self.last = {"method": method, "url": url, "headers": headers or {},
                     "params": params, "content": content}
        chunks = self._stream_chunks

        class _Streamed:
            status_code = self.status_code
            headers = {"content-type": self._content_type, **self._extra_headers}

            async def aiter_bytes(_self):
                for chunk in chunks:
                    yield chunk

        yield _Streamed()


class FakePubSub:
    def __init__(self, hub: "FakeRedis"):
        self._hub = hub
        self._queue: asyncio.Queue = asyncio.Queue()
        self._channels: list[str] = []

    async def subscribe(self, *channels: str) -> None:
        self._channels = list(channels)
        for ch in channels:
            self._hub._subs.setdefault(ch, []).append(self._queue)

    async def unsubscribe(self, *channels: str) -> None:
        for ch in channels or self._channels:
            try:
                self._hub._subs.get(ch, []).remove(self._queue)
            except ValueError:
                pass

    async def close(self) -> None:
        pass

    async def listen(self):
        yield {"type": "subscribe"}
        while True:
            data = await self._queue.get()
            yield {"type": "message", "data": data}


class FakeRedis:
    """Satisfies ``ports.RedisBus``: in-process pub/sub hub for the /ws fan-in."""

    def __init__(self):
        self._subs: dict[str, list[asyncio.Queue]] = {}
        # redis STREAMS (the signals carrier `sig:meeting:{row}`): key → [(id, fields)], in order
        self._streams: dict[str, list[tuple[str, dict]]] = {}
        self._seq = 0
        self._added = asyncio.Event()
        self.xread_keys: list[str] = []   # every stream key a reader asked for (deny tests read it)

    def pubsub(self) -> FakePubSub:
        return FakePubSub(self)

    async def publish(self, channel: str, data: str) -> None:
        for q in list(self._subs.get(channel, [])):
            await q.put(data)

    # ── streams, the redis-py asyncio shapes the gateway calls ──
    async def xadd(self, key: str, fields: dict) -> str:
        self._seq += 1
        entry_id = f"{self._seq}-0"
        self._streams.setdefault(key, []).append((entry_id, dict(fields)))
        self._added.set()
        self._added = asyncio.Event()
        return entry_id

    @staticmethod
    def _after(a: str, b: str) -> bool:
        pa, pb = [int(x) for x in a.split("-")], [int(x) for x in (b if b != "$" else "0-0").split("-")]
        return pa > pb

    async def xrevrange(self, key: str, max: str = "+", min: str = "-", count=None):
        self.xread_keys.append(key)
        rows = list(reversed(self._streams.get(key, [])))
        return rows[:count] if count else rows

    async def xread(self, streams: dict, count=None, block=None):
        self.xread_keys.extend(streams)
        deadline = asyncio.get_event_loop().time() + (block or 0) / 1000.0
        while True:
            out = []
            for key, last in streams.items():
                rows = [r for r in self._streams.get(key, []) if self._after(r[0], last)]
                if rows:
                    out.append([key, rows[:count] if count else rows])
            if out or block is None:
                return out
            remaining = deadline - asyncio.get_event_loop().time()
            if remaining <= 0:
                return []
            try:
                await asyncio.wait_for(self._added.wait(), remaining)
            except (asyncio.TimeoutError, TimeoutError):
                return []
