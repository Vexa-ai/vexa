"""Which calendars are connected: every page of admin-api's answer, or a failure that says so."""
from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.schedule.calendar_sync import CalendarConfigsUnavailable, fetch_configs
from vexa_meeting_api.outputs.transcripts.app import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

ADMIN = "http://admin-api:8001"
SECRET = "do-not-log-this-secret"


@pytest.fixture
def answers(monkeypatch):
    """Replies in order; returns the requests seen."""
    real, seen = httpx.AsyncClient, []

    def install(*replies):
        queue = list(replies)

        def handler(request):
            seen.append(request)
            reply = queue.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)

        monkeypatch.setattr(httpx, "AsyncClient",
                            lambda *a, **kw: real(*a, transport=httpx.MockTransport(handler), **kw))
        return seen
    return install


async def test_nobody_connected_is_an_empty_list(answers):
    answers({"configs": [], "next_cursor": None})
    assert await fetch_configs(ADMIN, SECRET) == []


async def test_every_page_is_read(answers):
    seen = answers({"configs": [{"user_id": 1}], "next_cursor": "a"},
                   {"configs": [], "next_cursor": "b"},
                   {"configs": [{"user_id": 2}], "next_cursor": None})
    assert await fetch_configs(ADMIN, SECRET) == [{"user_id": 1}, {"user_id": 2}]
    assert [r.url.params.get("cursor") for r in seen] == [None, "a", "b"]
    assert all(r.headers["X-Internal-Secret"] == SECRET for r in seen)


async def test_one_persons_sync_asks_for_that_person_only(answers):
    from vexa_meeting_api.schedule.calendar_sync.sync_now import UserSync
    seen = answers({"configs": [], "next_cursor": None})
    assert await UserSync(None, None, ADMIN, SECRET).now(7) is None
    assert [r.url.params.get("user_id") for r in seen] == ["7"]


async def test_the_sweep_asks_for_everybody(answers):
    seen = answers({"configs": [], "next_cursor": None})
    await fetch_configs(ADMIN, SECRET)
    assert [r.url.params.get("user_id") for r in seen] == [None]


async def test_an_admin_api_that_does_not_page_is_read_whole(answers):
    answers({"configs": [{"user_id": 1}]})
    assert await fetch_configs(ADMIN, SECRET) == [{"user_id": 1}]


@pytest.mark.parametrize("replies, reason", [
    ([httpx.Response(403, json={"detail": "no"})], "refused"),
    ([httpx.Response(500, text="database down")], "upstream_status"),
    ([httpx.Response(200, text="not json")], "response_shape"),
    ([{"wrong": []}], "response_shape"),
    ([httpx.ConnectError(f"dial {ADMIN}")], "unreachable"),
    ([{"configs": [{"user_id": 1}], "next_cursor": "a"}, httpx.Response(500)], "upstream_status"),
    ([{"configs": [], "next_cursor": "a"}, {"configs": [], "next_cursor": "a"}], "response_shape"),
    ([{"configs": [], "next_cursor": 7}], "response_shape"),
])
async def test_anything_short_of_the_whole_answer_raises(answers, replies, reason):
    answers(*replies)
    with pytest.raises(CalendarConfigsUnavailable) as caught:
        await fetch_configs(ADMIN, SECRET)
    assert caught.value.reason == reason
    assert SECRET not in str(caught.value) and "database" not in str(caught.value)


async def test_an_unconfigured_lookup_raises():
    with pytest.raises(CalendarConfigsUnavailable, match="not_configured"):
        await fetch_configs("", SECRET)


@pytest.mark.parametrize("path", ["/user/calendar/sync", "/user/calendars/c1/sync"])
def test_sync_now_tells_a_failed_lookup_from_no_calendar(path):
    async def fails(user_id, calendar_id=None):
        raise CalendarConfigsUnavailable("unreachable")

    async def nothing(user_id, calendar_id=None):
        return None

    def post(sync_now):
        app = create_app(InMemoryTranscriptStore(), None, calendar_sync_now=sync_now)
        return TestClient(app).post(path, headers={"X-User-Id": "7"})

    failed = post(fails)
    assert failed.status_code == 503 and failed.headers["Retry-After"]
    assert post(nothing).status_code == 404
