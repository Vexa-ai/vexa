"""The first requests of a fresh process are answered, however slowly the library's session manager starts."""
from __future__ import annotations

import asyncio
import contextlib

import httpx
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from vexa_mcp import create_app, streamable_http

INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}}
HEADERS = {"accept": "application/json, text/event-stream", "authorization": "Bearer vxa_bot_test"}


def _first_requests(count: int) -> list[httpx.Response]:
    app = create_app("http://gateway.test",
                     transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            try:
                return await asyncio.gather(*(client.post("/mcp", json=INITIALIZE, headers=HEADERS)
                                              for _ in range(count)))
            finally:
                await app.state.mcp._http_transport.shutdown()

    return asyncio.run(run())


def _slow_start(monkeypatch, seconds: float) -> None:
    started = StreamableHTTPSessionManager.run

    @contextlib.asynccontextmanager
    async def slow(self):
        await asyncio.sleep(seconds)
        async with started(self):
            yield

    monkeypatch.setattr(StreamableHTTPSessionManager, "run", slow)


def test_requests_that_arrive_together_are_all_answered(monkeypatch):
    _slow_start(monkeypatch, 0.4)
    assert [r.status_code for r in _first_requests(3)] == [200, 200, 200]


def test_a_manager_that_does_not_start_is_a_retry_not_a_fault(monkeypatch):
    _slow_start(monkeypatch, 60)
    monkeypatch.setattr(streamable_http, "MANAGER_START_S", 0.2)
    answer = _first_requests(1)[0]
    assert (answer.status_code, answer.headers.get("retry-after")) == (503, "2")
