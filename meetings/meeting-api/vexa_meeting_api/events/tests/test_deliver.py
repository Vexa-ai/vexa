"""`deliver` tells a fact that was certainly not taken from one that may have been. No network."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from vexa_meeting_api.events import bus


@pytest.mark.parametrize("fault, outcome", [
    (httpx.ConnectError("refused"), bus.NOT_SENT),
    (httpx.ConnectTimeout("no route"), bus.NOT_SENT),
    (httpx.ReadTimeout("no answer"), bus.UNKNOWN),
    (httpx.RemoteProtocolError("closed"), bus.UNKNOWN),
])
def test_a_fault_is_not_sent_only_when_no_connection_was_made(monkeypatch, fault, outcome):
    monkeypatch.setenv("VEXA_FLOWS_API_URL", "http://flows.test")

    async def post(self, *args, **kwargs):
        raise fault
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert asyncio.run(bus.deliver("meeting.shared", "share-1", {"uid": "1"})) == outcome
    assert asyncio.run(bus.publish("meeting.shared", "share-1", {"uid": "1"})) is False


@pytest.mark.parametrize("status, outcome", [(202, bus.LANDED), (503, bus.NOT_SENT)])
def test_an_answer_is_landed_or_refused(monkeypatch, status, outcome):
    monkeypatch.setenv("VEXA_FLOWS_API_URL", "http://flows.test")

    async def post(self, *args, **kwargs):
        return httpx.Response(status)
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert asyncio.run(bus.deliver("meeting.shared", "share-1", {"uid": "1"})) == outcome


def test_no_intake_here_is_not_sent(monkeypatch):
    monkeypatch.delenv("VEXA_FLOWS_API_URL", raising=False)
    assert asyncio.run(bus.deliver("meeting.shared", "share-1", {"uid": "1"})) == bus.NOT_SENT
