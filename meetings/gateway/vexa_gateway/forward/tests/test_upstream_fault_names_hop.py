"""A gateway fault says which hop failed (Vexa-ai/vexa#1783).

A bare `upstream timeout` does not tell whether Vexa or a connected service was slow. The gateway's own answers keep `detail` as
it was (clients and docs read it) and say beside it, typed: the hop (`gateway → <service>`), that
the service is Vexa's own, and a sentence a tool result renders first (`reason: message`).

The hops are ordered so the INNER one gives up first: the MCP tool call waits longer than the
gateway's forward, so a slow service is reported by the gateway with its hop named, never as the
MCP client's own anonymous timeout.
"""
import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_gateway.forward import http as forward_http
from vexa_gateway import create_app
from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis

AUTH = {"x-api-key": VALID_KEY}


class _Failing(FakeDownstream):
    def __init__(self, exc: Exception):
        super().__init__(status_code=200, body={})
        self.exc = exc

    async def request(self, method, url, **kw):
        raise self.exc


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    async def _no_wait(_s):
        return None
    monkeypatch.setattr(forward_http, "_retry_sleep", _no_wait)


def _client(ds):
    return TestClient(create_app(FakeAuthorizer(), ds, FakeRedis(), meeting_api_url="http://meeting-api:8080"))


def test_a_slow_service_is_named_as_the_hop_that_timed_out():
    r = _client(_Failing(httpx.ReadTimeout("slow"))).post(
        "/bots", headers=AUTH, json={"platform": "google_meet", "native_meeting_id": "abc"})
    assert r.status_code == 504
    body = r.json()
    assert body["detail"] == "upstream timeout"
    assert body["reason"] == "upstream_timeout" and body["source"] == "vexa"
    assert body["hop"] == "gateway → meeting-api"
    assert "meeting-api" in body["message"] and "not the connected service" in body["message"]


def test_an_unreachable_service_is_named_too():
    r = _client(_Failing(httpx.ReadError("reset"))).get("/bots/status", headers=AUTH)
    assert r.status_code == 502
    body = r.json()
    assert body["detail"] == "upstream unreachable: ReadError"
    assert body["reason"] == "upstream_unreachable" and body["hop"] == "gateway → meeting-api"


def test_the_gateway_forward_gives_up_before_the_mcp_tool_call():
    from vexa_gateway.forward.http import FORWARD_BUDGET_S
    assert FORWARD_BUDGET_S == 30.0


def test_the_forward_client_waits_the_one_forward_budget(monkeypatch):
    from vexa_gateway import adapters
    from vexa_gateway.forward import http as forward_http
    monkeypatch.setattr(forward_http, "FORWARD_BUDGET_S", 12.0)
    _, downstream = adapters.build_auth_and_downstream("http://admin.test", "http://meeting.test")
    assert downstream._client.timeout.read == 12.0
