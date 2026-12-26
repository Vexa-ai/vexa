"""One send to a customer has one deadline, however many addresses its host has, and holds up nothing else."""
from __future__ import annotations

import asyncio
import threading
import time

import httpx
import pytest

from vexa_meeting_api.events.webhooks import WebhookSink, http_transport
from vexa_meeting_api.events.webhooks.attempt import transport_error_category
from vexa_meeting_api.events.webhooks.envelope import build_envelope
from vexa_meeting_api.events.webhooks.retry_worker import DEFAULT_LEASE_SECONDS
from vexa_shared.outbound_url import lookup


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


async def test_of_a_long_answer_only_the_beginning_is_read(monkeypatch):
    sent = 0

    async def long_answer():
        nonlocal sent
        for _ in range(100):
            sent += 1
            yield b"x" * 16 * 1024

    async def answers(request):
        return httpx.Response(200, content=long_answer())

    monkeypatch.setattr(http_transport, "build_pinned_transport", lambda: httpx.MockTransport(answers))
    answer = await http_transport.pinned_transport("https://hooks.example.test/in", b"{}", {})
    assert answer.status_code == 200
    assert sent <= http_transport.CUSTOMER_ANSWER_BYTES // (16 * 1024) + 1


def test_the_deadline_is_well_under_the_retry_lease():
    assert http_transport.CUSTOMER_DEADLINE_S <= DEFAULT_LEASE_SECONDS / 2


async def test_a_send_waits_for_the_lookup_beside_the_loop_until_its_limit(receiver, monkeypatch):
    monkeypatch.setattr(lookup, "LOOKUP_LIMIT_S", 0.3)
    over = threading.Event()
    turns = 0

    async def others():
        nonlocal turns
        while True:
            await asyncio.sleep(0.01)
            turns += 1

    beside = asyncio.create_task(others())
    sink = WebhookSink(transport=receiver, resolver=lambda host: over.wait(3) and [])
    result = await sink.deliver("https://hooks.example.test/in", build_envelope("meeting.completed", {}), "s")
    beside.cancel()
    over.set()
    assert result.status == "failed" and "could not be resolved" in result.error   # no queue in this test
    assert receiver.received == []
    assert turns > 5
