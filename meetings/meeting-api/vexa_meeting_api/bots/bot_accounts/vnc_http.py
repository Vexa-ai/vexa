"""VncUpstream over the bots network: HTTP for the screen client's files, a websocket for the stream."""
from __future__ import annotations

from typing import Any


class _WebsocketsSocket:
    def __init__(self, ws: Any):
        self._ws = ws

    async def send(self, data):
        await self._ws.send(data)

    async def recv(self):
        return await self._ws.recv()

    async def close(self):
        try:
            await self._ws.close()
        except Exception:  # noqa: BLE001 — closing a dead socket is not a fault
            pass


class HttpVncUpstream:
    """The websocket library is imported inside `connect`: only the production image carries it."""

    #: The largest noVNC file meeting-api relays (its biggest bundle is well under this).
    MAX_FILE_BYTES = 8 * 1024 * 1024

    async def fetch(self, url):
        import httpx

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            r = await client.get(url)
        body = r.content[: self.MAX_FILE_BYTES + 1]
        if len(body) > self.MAX_FILE_BYTES:
            return 502, "text/plain", b""
        return r.status_code, r.headers.get("content-type") or "application/octet-stream", body

    async def probe(self, url):
        import httpx

        try:
            async with httpx.AsyncClient(timeout=2.0, follow_redirects=False) as client:
                r = await client.get(url)
            return r.status_code < 500
        except Exception:  # noqa: BLE001 — not answering yet is the answer
            return False

    async def connect(self, url, *, subprotocols):
        try:
            from websockets.asyncio.client import connect
        except ImportError:  # websockets < 13
            from websockets import connect  # type: ignore[no-redef]

        ws = await connect(url, subprotocols=subprotocols or None, max_size=None, open_timeout=10)
        return _WebsocketsSocket(ws), getattr(ws, "subprotocol", None)
