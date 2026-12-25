"""One send to a customer has one deadline, however many addresses its host has."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest

from vexa_meeting_api.events.webhooks import http_transport
from vexa_meeting_api.events.webhooks.attempt import transport_error_category
from vexa_meeting_api.events.webhooks.retry_worker import DEFAULT_LEASE_SECONDS


async def test_a_send_that_hangs_ends_at_the_deadline(monkeypatch):
    async def hangs(request):
        await asyncio.sleep(5)
        return httpx.Response(200)

    monkeypatch.setattr(http_transport, "build_pinned_transport", lambda: httpx.MockTransport(hangs))
    monkeypatch.setattr(http_transport, "CUSTOMER_DEADLINE_S", 0.2)
    started = time.monotonic()
    with pytest.raises(Exception) as raised:
        await http_transport.pinned_transport("https://hooks.example.test/in", b"{}", {})
    assert time.monotonic() - started < 2
    assert transport_error_category(raised.value) == "transport_timeout"


def test_the_deadline_is_well_under_the_retry_lease():
    assert http_transport.CUSTOMER_DEADLINE_S <= DEFAULT_LEASE_SECONDS / 2
