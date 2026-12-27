"""Which bots stand in a waiting room with an owner to tell, and the mark that they were told, on real Postgres.

Opt-in: MEETING_API_TEST_DATABASE_URL, as tests/postgres/test_seat_count.py."""
from __future__ import annotations

from datetime import datetime, timezone

from vexa_meeting_api.bots.lifecycle.still_waiting import TOLD_AGAIN, tell_again
from vexa_meeting_api.events.webhooks.sink import DeliveryResult
from tests.postgres.test_seat_count import _run, pytestmark  # noqa: F401

SINCE = "2026-07-28T10:00:20.500Z"
TRAIL = [{"from": "joining", "to": "awaiting_admission", "timestamp": SINCE}]
HOOK = {"webhook_url": "https://hook.example/x", "status_transition": TRAIL}
LATER = datetime(2026, 7, 28, 10, 6, tzinfo=timezone.utc)


class _Sink:
    def __init__(self):
        self.sent = []

    async def deliver(self, url, envelope, webhook_secret=None, **_):
        self.sent.append(envelope)
        return DeliveryResult(status="delivered", status_code=200)


def test_only_a_bot_that_waits_and_has_an_address_is_told_of_and_only_once():
    async def body(c):
        waits = await c.row("aaa-aaaa-aaa", status="awaiting_admission", data=HOOK)
        await c.row("bbb-bbbb-bbb", status="active", data=HOOK)
        await c.row("ccc-cccc-ccc", status="awaiting_admission", data={"status_transition": TRAIL})
        await c.row("ddd-dddd-ddd", status="awaiting_admission", data={**HOOK, "webhook_url": ""})
        assert await c.repo.list_waiting_for_admission() == [{"id": waits, "trail": TRAIL, "told_again": None}]
        sink = _Sink()
        assert await tell_again(c.repo, sink, None, after_s=300, now=LATER) == 1
        assert await tell_again(c.repo, sink, None, after_s=300, now=LATER) == 0
        assert len(sink.sent) == 1
        [row] = await c.repo.list_waiting_for_admission()
        assert row["told_again"] == SINCE
        assert (await c.repo.get_meeting(waits))["data"][TOLD_AGAIN] == SINCE

    _run(body)
