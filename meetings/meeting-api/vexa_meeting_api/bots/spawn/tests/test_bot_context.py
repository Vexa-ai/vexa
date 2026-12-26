"""One start's lookup of the person's bot settings: a passing fault is asked about again, a lasting one is logged."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from vexa_meeting_api.bots.spawn import bot_context


@pytest.fixture
def identity(monkeypatch):
    """Identity answering from a list, one entry a call; an exception in the list is raised."""
    answers, asked, logged = [], [], []

    def handler(request):
        asked.append(request.url.path)
        answer = answers[min(len(asked), len(answers)) - 1]
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.AsyncClient
    monkeypatch.setenv("ADMIN_API_URL", "http://admin-api")
    monkeypatch.setenv("INTERNAL_API_SECRET", "s" * 32)
    monkeypatch.setattr(bot_context.httpx, "AsyncClient",
                        lambda **kw: client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(bot_context, "log_event", lambda event, **kw: logged.append((event, kw["fields"]["reason"])))
    return answers, asked, logged


@pytest.mark.parametrize("fault", [httpx.Response(503), httpx.ConnectError("down")])
def test_a_passing_fault_does_not_lose_the_persons_settings(identity, fault):
    answers, asked, logged = identity
    answers[:] = [fault, httpx.Response(200, json={"bot_name": "Ada's notes"})]
    assert asyncio.run(bot_context.fetch_bot_context(7)) == {"bot_name": "Ada's notes"}
    assert len(asked) == 2 and logged == []


@pytest.mark.parametrize("answer, calls, reason", [
    (httpx.Response(503), 2, "status 503"),
    (httpx.ConnectError("down"), 2, "ConnectError"),
    (httpx.Response(404), 1, "status 404"),
    (httpx.Response(200, json=[]), 1, "not an object"),
])
def test_a_lasting_fault_is_logged_and_the_start_goes_on(identity, answer, calls, reason):
    answers, asked, logged = identity
    answers[:] = [answer]
    assert asyncio.run(bot_context.fetch_bot_context(7)) == {}
    assert len(asked) == calls and logged == [("bot_context_unavailable", reason)]


def test_without_an_address_nothing_is_asked_or_logged(identity, monkeypatch):
    _, asked, logged = identity
    monkeypatch.delenv("ADMIN_API_URL")
    assert asyncio.run(bot_context.fetch_bot_context(7)) == {}
    assert asked == [] and logged == []
