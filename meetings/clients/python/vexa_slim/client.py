"""The Slim SDK — the meetings control plane behind one gateway edge:

    slim.meetings.*  → send and stop a bot, read a transcript, follow it while it grows

The client knows ONLY the gateway base URL and the X-API-Key — no redis, no per-domain hosts.
"""
from __future__ import annotations

import asyncio

import httpx


class MeetingsApi:
    """The meetings control plane, at the gateway's public paths (api.v1)."""

    def __init__(self, base: str, headers: dict, timeout: float) -> None:
        self._base = base
        self._headers = headers
        self._timeout = timeout

    def url(self, path: str) -> str:
        return f"{self._base}{path}"

    async def send_bot(self, native: str, *, url: str, platform: str = "google_meet",
                       bot_name: str = "VexaSlim", language: str = "en") -> dict:
        body = {"platform": platform, "native_meeting_id": native,
                "bot_name": bot_name, "language": language, "meeting_url": url}
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.post(self.url("/bots"), headers=self._headers, json=body)
            r.raise_for_status()
            return r.json()

    async def stop_bot(self, native: str, *, platform: str = "google_meet") -> int:
        async with httpx.AsyncClient(timeout=30.0) as c:
            r = await c.delete(self.url(f"/bots/{platform}/{native}"), headers=self._headers)
            return r.status_code

    async def transcript(self, native: str, *, platform: str = "google_meet") -> "dict | None":
        """The meeting's transcript as it stands now (`{status, segments, …}`), or None when the
        account has no such meeting yet."""
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(self.url(f"/transcripts/{platform}/{native}"), headers=self._headers)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()

    async def watch(self, native: str, *, seconds: float, platform: str = "google_meet",
                    every: float = 2.0, on_segment=None) -> list:
        """Read the transcript every `every` seconds until `seconds` pass; hand each new or changed
        segment to `on_segment`. Returns the segments of the last read."""
        seen: dict = {}
        segments: list = []
        deadline = asyncio.get_running_loop().time() + seconds
        while True:
            doc = await self.transcript(native, platform=platform)
            segments = (doc or {}).get("segments") or []
            for seg in segments:
                key = (seg.get("speaker"), seg.get("start"))
                if seen.get(key) != seg.get("text"):
                    seen[key] = seg.get("text")
                    if on_segment:
                        on_segment(seg)
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                return segments
            await asyncio.sleep(min(every, left))


class Slim:
    """The gateway-only client: `slim.meetings` and `slim.auth_me()`."""

    def __init__(self, base: str, key: str, *, timeout: float = 15.0) -> None:
        self.base = base
        # X-API-Key is the ONLY auth: the gateway resolves it → user and injects X-User-Id downstream.
        self._headers = {"X-API-Key": key, "Content-Type": "application/json"}
        self._timeout = timeout
        self.meetings = MeetingsApi(base, self._headers, timeout)

    async def auth_me(self) -> dict:
        """`GET /auth/me` — the subject the gateway resolves this key to (identity-read at the edge).
        Raises on an unresolvable key, so it doubles as a connection verify."""
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            r = await c.get(f"{self.base}/auth/me", headers=self._headers)
            r.raise_for_status()
            return r.json()
