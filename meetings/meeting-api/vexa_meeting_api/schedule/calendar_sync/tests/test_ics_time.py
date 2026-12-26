"""One feed has a bound on its whole time, whichever client fetches it. Offline."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest

import vexa_shared.outbound_url as outbound_url
from vexa_meeting_api.schedule.calendar_sync import fetch as cal_fetch

URL = "https://calendar.example.com/private-abc/basic.ics"
FEED = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n"


async def _fetch(monkeypatch, handler, *, shared: bool):
    monkeypatch.setattr(outbound_url, "build_pinned_transport", lambda **_: httpx.MockTransport(handler))
    if not shared:
        return await cal_fetch.fetch_ics(URL)
    async with cal_fetch.build_ics_client() as client:
        return await cal_fetch.fetch_ics(URL, client=client)


def _answer(*, begins_after=0.0, ends_after=0.0):
    async def body():
        for character in FEED:
            yield character.encode()
        await asyncio.sleep(ends_after)

    async def answer(request):
        await asyncio.sleep(begins_after)
        return httpx.Response(200, content=body())
    return answer


@pytest.mark.parametrize("shared", [False, True], ids=["its own client", "a shared client"])
@pytest.mark.parametrize("late", ["begins_after", "ends_after"])
async def test_a_feed_is_given_up_when_its_time_is_over(late, shared, monkeypatch):
    monkeypatch.setattr(cal_fetch, "MAX_FETCH_S", 0.2)
    began = time.monotonic()
    text, reason = await _fetch(monkeypatch, _answer(**{late: 30}), shared=shared)
    assert text is None and "too long" in reason
    assert time.monotonic() - began < 3


async def test_a_feed_inside_the_time_is_read_whole(monkeypatch):
    monkeypatch.setattr(cal_fetch, "MAX_FETCH_S", 5)
    assert await _fetch(monkeypatch, _answer(), shared=True) == (FEED, None)


async def test_a_server_that_cannot_be_reached_keeps_its_own_reason(monkeypatch):
    def refused(request):
        raise httpx.ConnectError("refused")

    text, reason = await _fetch(monkeypatch, refused, shared=True)
    assert text is None and "couldn't reach the URL" in reason
