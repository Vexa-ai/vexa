"""The owner of a bot that still stands in the waiting room is told a second time, once."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from vexa_meeting_api.boot.loops_outbound import still_waiting
from vexa_meeting_api.bots.lifecycle.still_waiting import TOLD_AGAIN, tell_again
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks import DEFAULT_ENABLED_EVENTS, WAITING_EVENT, WebhookSink, clean_meeting_data
from vexa_meeting_api.events.webhooks.sink import DeliveryResult, is_event_enabled

SINCE = "2026-07-28T10:00:20.500Z"
AT_THE_DOOR = datetime(2026, 7, 28, 10, 0, 20, 500000, tzinfo=timezone.utc)
LATER = AT_THE_DOOR + timedelta(seconds=301)


class _Sink:
    def __init__(self):
        self.sent = []

    async def deliver(self, url, envelope, webhook_secret=None, *, events_config=None, label="", **_):
        self.sent.append(envelope)
        return DeliveryResult(status="delivered", status_code=200)


def _repo(*, status="awaiting_admission", trail=None, **data):
    repo = InMemoryMeetingRepo()
    trail = [{"from": "joining", "to": "awaiting_admission", "timestamp": SINCE}] if trail is None else trail
    row = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="abc-defg-hij", data={
        "webhook_url": "https://hook.example/x", "status_transition": trail, **data}))
    repo._table.meetings[row["id"]]["status"] = status
    return repo, row["id"]


def _pass(repo, sink, now=LATER, after_s=300):
    return asyncio.run(tell_again(repo, sink, None, after_s=after_s, now=now))


def test_told_once_more_with_the_same_wait_and_no_move():
    repo, meeting_id = _repo(leave_times={"max_wait_for_admission": 900_000})
    sink = _Sink()
    assert _pass(repo, sink) == 1
    assert _pass(repo, sink, now=LATER + timedelta(minutes=3)) == 0
    [told] = sink.sent
    assert told["event_type"] == WAITING_EVENT
    assert told["data"]["waiting"] == {"since": SINCE, "until": "2026-07-28T10:15:20.500Z"}
    assert told["data"]["meeting"]["id"] == meeting_id
    assert "status_change" not in told["data"]
    assert TOLD_AGAIN not in told["data"]["meeting"]["data"]


def test_not_before_its_time():
    repo, _ = _repo()
    sink = _Sink()
    assert _pass(repo, sink, now=AT_THE_DOOR + timedelta(seconds=299)) == 0
    assert sink.sent == []


def test_a_second_wait_of_the_same_call_is_told_of_on_its_own():
    repo, meeting_id = _repo()
    sink = _Sink()
    _pass(repo, sink)
    again = "2026-07-28T10:10:00.000Z"
    repo._table.meetings[meeting_id]["data"]["status_transition"] += [
        {"from": "awaiting_admission", "to": "needs_help", "timestamp": "2026-07-28T10:09:00.000Z"},
        {"from": "needs_help", "to": "awaiting_admission", "timestamp": again}]
    assert _pass(repo, sink, now=AT_THE_DOOR + timedelta(minutes=12)) == 0
    assert _pass(repo, sink, now=AT_THE_DOOR + timedelta(minutes=16)) == 1
    assert [e["data"]["waiting"]["since"] for e in sink.sent] == [SINCE, again]
    assert sink.sent[0]["event_id"] != sink.sent[1]["event_id"]


def test_nothing_for_a_bot_that_is_in_was_stopped_or_has_no_address():
    for repo, _ in (_repo(status="active"), _repo(stop_requested=True), _repo(webhook_url=""),
                    _repo(trail=[]), _repo(trail=[{"to": "awaiting_admission", "timestamp": "no time"}])):
        sink = _Sink()
        assert _pass(repo, sink) == 0
        assert sink.sent == []


def test_let_in_between_the_look_and_the_notice():
    repo, meeting_id = _repo()
    marked = repo.merge_meeting_data

    async def let_in(*args, **kwargs):
        repo._table.meetings[meeting_id]["status"] = "active"
        return await marked(*args, **kwargs)

    repo.merge_meeting_data = let_in
    sink = _Sink()
    assert _pass(repo, sink) == 0
    assert sink.sent == []


def test_the_loop_is_not_started_until_a_time_is_set():
    def parts(after_s):
        return SimpleNamespace(settings=SimpleNamespace(loops=SimpleNamespace(waiting_told_again_after=after_s)),
                               meeting_repo=InMemoryMeetingRepo())

    assert still_waiting(parts(0)) is None
    assert still_waiting(parts(300)) is not None


def test_by_default_only_where_the_deployment_says_so_and_never_against_a_choice():
    everybody = DEFAULT_ENABLED_EVENTS | {WAITING_EVENT}
    assert not is_event_enabled(None, WAITING_EVENT)
    assert is_event_enabled(None, WAITING_EVENT, everybody)
    assert is_event_enabled({}, WAITING_EVENT, everybody)
    assert not is_event_enabled({"meeting.started": True}, WAITING_EVENT, everybody)     # picked its events, not this one
    assert is_event_enabled({"meeting.started": True}, "meeting.completed", everybody)   # as before
    assert is_event_enabled({WAITING_EVENT: True}, WAITING_EVENT)
    assert not is_event_enabled({WAITING_EVENT: False}, WAITING_EVENT, everybody)
    assert is_event_enabled(None, "meeting.completed", everybody)


def test_the_sink_filters_by_the_set_it_was_given():
    async def post(url, body, headers):  # pragma: no cover - never reached: the filter comes first
        raise AssertionError("sent")

    held = asyncio.run(WebhookSink(post).deliver("https://hook.example/x", {"event_type": WAITING_EVENT}))
    assert held.status == "suppressed"
    past = asyncio.run(WebhookSink(post, default_events=DEFAULT_ENABLED_EVENTS | {WAITING_EVENT}).deliver(
        "http://127.0.0.1/x", {"event_type": WAITING_EVENT}))
    assert past.status == "blocked"     # past the filter, stopped at the address check


def test_the_mark_leaves_in_no_payload():
    assert clean_meeting_data({TOLD_AGAIN: SINCE, "title": "x"}) == {"title": "x"}
