"""A buffered forward has one deadline for the whole of it, connection attempts included.

The client's own deadline holds each phase of one attempt. Attempts made again while a service restarts, then a
slow answer, could together outlast the MCP's tool call, which then gave its own anonymous timeout instead of
the gateway's answer that names the hop.
"""
import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_gateway import create_app
from vexa_gateway.forward import http as forward_http
from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis
from vexa_gateway.routing.routes import mcp as mcp_routes

AUTH = {"x-api-key": VALID_KEY}


class _RestartThenSlow(FakeDownstream):
    """Refuses the first connection, as a service being replaced does, then answers after ``slow`` seconds."""

    def __init__(self, slow: float):
        super().__init__(status_code=200, body={"ok": True})
        self.slow, self.calls = slow, 0

    async def request(self, method, url, **kw):
        self.calls += 1
        if self.calls == 1:
            raise httpx.ConnectError("connection refused")
        await asyncio.sleep(self.slow)
        return await super().request(method, url, **kw)


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    async def _no_wait(_s):
        return None
    monkeypatch.setattr(forward_http, "_retry_sleep", _no_wait)
    monkeypatch.setattr(forward_http, "FORWARD_BUDGET_S", 0.3, raising=False)


class _SlowKeyCheck(FakeAuthorizer):
    """Takes ``slow`` seconds to say who the key belongs to."""

    def __init__(self, slow: float):
        super().__init__()
        self.slow = slow

    async def resolve(self, api_key):
        await asyncio.sleep(self.slow)
        return await super().resolve(api_key)


def _client(ds, authorizer=None):
    return TestClient(create_app(authorizer or FakeAuthorizer(), ds, FakeRedis(),
                                 meeting_api_url="http://meeting-api:8080"))


def test_a_restart_then_a_slow_answer_is_the_gateways_504_within_the_budget():
    ds = _RestartThenSlow(slow=3.0)
    started = time.monotonic()
    r = _client(ds).get("/bots/status", headers=AUTH)
    elapsed = time.monotonic() - started
    assert r.status_code == 504
    body = r.json()
    assert body["reason"] == "upstream_timeout" and body["hop"] == "gateway → meeting-api"
    assert ds.calls == 2
    assert elapsed < 2.0


def test_a_row_with_its_own_deadline_is_not_cut_at_the_default_budget():
    ds = _RestartThenSlow(slow=0.6)
    r = _client(ds).post("/meetings/42/transcribe", headers=AUTH, json={})
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_the_time_the_key_check_took_is_spent_from_the_budget():
    r = _client(_RestartThenSlow(slow=0.2), _SlowKeyCheck(slow=0.2)).get("/bots/status", headers=AUTH)
    assert r.status_code == 504 and r.json()["reason"] == "upstream_timeout"


def test_a_timeout_on_a_request_that_changes_something_says_it_may_have_been_carried_out():
    r = _client(_RestartThenSlow(slow=3.0)).post(
        "/bots", headers=AUTH, json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert r.status_code == 504
    assert "check before you repeat it" in r.json()["message"]
    r = _client(_RestartThenSlow(slow=3.0)).get("/bots/status", headers=AUTH)
    assert r.json()["message"].endswith("Retry in a moment.")


def test_an_mcp_message_outlasts_the_tool_call_it_carries():
    ds = FakeDownstream()
    r = _client(ds).post("/mcp", headers=AUTH, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 200
    assert (ds.last["timeout"] or 0) > 35
    assert ds.last["timeout"] == mcp_routes.MCP_MESSAGE_TIMEOUT_S
