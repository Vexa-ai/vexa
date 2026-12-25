"""`bot.waiting_for_admission`: the meeting's owner hears at once that the bot waits in the waiting room.

Sent once per wait, beside the move's `meeting.status_change`, and only to a subscriber that turned it on.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.lifecycle import LifecycleSink, MeetingStore, TransitionSource
from vexa_meeting_api.bots.lifecycle import status_webhook
from vexa_meeting_api.bots.lifecycle.status_webhook import build_status_change_envelope, build_typed_envelope
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.events.webhooks.sink import DeliveryResult, is_event_enabled

WAITING = "bot.waiting_for_admission"
OLD_TYPED = {"meeting.status_change": True, "meeting.started": True, "meeting.completed": True, "bot.failed": True}
LIMIT_MS = 900_000


class _FilteringSink:
    """Records what the real per-client event filter lets through, and what it holds back."""

    def __init__(self):
        self.sent, self.held = [], []

    async def deliver(self, url, envelope, webhook_secret=None, *, scope="per-client",
                      events_config=None, label="", metadata=None):
        if not is_event_enabled(events_config, envelope.get("event_type", "")):
            self.held.append(envelope)
            return DeliveryResult(status="suppressed")
        self.sent.append(envelope)
        return DeliveryResult(status="delivered", status_code=200)


def _event(status, ts, **extra):
    return {"connection_id": "sess-uid", "container_id": "mtg-abc123-bot", "status": status, "timestamp": ts, **extra}


JOINING = _event("joining", "2026-07-28T10:00:00.000Z")
WAITS = _event("awaiting_admission", "2026-07-28T10:00:20.500Z")
ACTIVE = _event("active", "2026-07-28T10:03:00.000Z")


def _client(events, *, leave_times=None):
    repo, sink = InMemoryMeetingRepo(), _FilteringSink()
    data = {"webhook_url": "https://hook.example/x", "webhook_secret": "s3cr3t"}
    if events is not None:
        data["webhook_events"] = events
    if leave_times is not None:
        data["leave_times"] = leave_times
    m = asyncio.run(repo.create_meeting(user_id=1, platform="google_meet", native_meeting_id="abc-defg-hij", data=data))
    asyncio.run(repo.create_session(meeting_id=m["id"], session_uid="sess-uid"))
    return TestClient(create_app(open_callbacks=True, meeting_repo=repo, webhook_sink=sink)), sink


def _post(client, event):
    r = client.post("/bots/internal/callback/lifecycle", json=event)
    assert r.status_code == 200, r.text


def _of(sink, event_type):
    return [e for e in sink.sent if e["event_type"] == event_type]


def test_one_event_per_wait_with_since_and_until():
    client, sink = _client({WAITING: True}, leave_times={"max_wait_for_admission": LIMIT_MS})
    _post(client, JOINING)
    _post(client, WAITS)
    _post(client, WAITS)    # the bot reports the same wait again
    _post(client, ACTIVE)
    told = _of(sink, WAITING)
    assert len(told) == 1
    data = told[0]["data"]
    assert data["meeting"]["platform"] == "google_meet"
    assert data["meeting"]["native_meeting_id"] == "abc-defg-hij"
    assert data["meeting"]["status"] == "awaiting_admission"
    assert data["waiting"] == {"since": "2026-07-28T10:00:20.500Z", "until": "2026-07-28T10:15:20.500Z"}
    assert data["status_change"]["from"] == "joining" and data["status_change"]["to"] == "awaiting_admission"


def test_until_is_null_when_the_meeting_states_no_limit():
    client, sink = _client({WAITING: True})
    _post(client, JOINING)
    _post(client, WAITS)
    assert _of(sink, WAITING)[0]["data"]["waiting"] == {"since": "2026-07-28T10:00:20.500Z", "until": None}


def test_none_when_the_bot_is_let_in_without_waiting():
    client, sink = _client({**OLD_TYPED, WAITING: True})
    _post(client, JOINING)
    _post(client, ACTIVE)
    assert _of(sink, WAITING) == []
    assert [e["event_type"] for e in sink.sent] == [
        "meeting.status_change", "meeting.status_change", "meeting.started"]


@pytest.mark.parametrize("events", [None, {}, {"meeting.status_change": True}, dict(OLD_TYPED), {WAITING: False}])
def test_an_account_that_did_not_choose_it_gets_nothing_new(events):
    client, sink = _client(events, leave_times={"max_wait_for_admission": LIMIT_MS})
    _post(client, JOINING)
    _post(client, WAITS)
    assert _of(sink, WAITING) == []
    expected = ["meeting.status_change", "meeting.status_change"] if (events or {}).get("meeting.status_change") else []
    assert [e["event_type"] for e in sink.sent] == expected


def _apply(sink, *events):
    change = None
    for event in events:
        change = sink.apply_change(event, transition_source=TransitionSource.BOT_CALLBACK)
    return change


def test_a_resend_carries_the_same_id_and_a_second_wait_a_new_one():
    sink = LifecycleSink(store=MeetingStore())
    first = _apply(sink, JOINING, WAITS)
    first_id = build_typed_envelope(first)["event_id"]
    assert build_typed_envelope(first)["event_id"] == first_id
    second = _apply(sink, _event("needs_help", "2026-07-28T10:01:00.000Z", reason="consent_required"),
                    _event("awaiting_admission", "2026-07-28T10:02:00.000Z"))
    second_env = build_typed_envelope(second)
    assert second_env["event_id"] != first_id
    assert second_env["data"]["waiting"]["since"] == "2026-07-28T10:02:00.000Z"
    # The same session made again from its stored trail names the same wait.
    again = LifecycleSink(store=MeetingStore())
    again.store.rehydrate("sess-uid", "needs_help", {"status_transition": first.record.status_transition[:-1]})
    replayed = again.apply_change(_event("awaiting_admission", "2026-07-28T10:02:00.000Z"),
                                  transition_source=TransitionSource.BOT_CALLBACK)
    assert build_typed_envelope(replayed)["event_id"] == second_env["event_id"]


# ── the older events, byte for byte ──────────────────────────────────────────────────────────────────
# Every envelope the builders made before this event existed, for one fixed run, at a fixed clock. The hash
# below was taken from the same function run on the code before `bot.waiting_for_admission`.

class _FixedClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 7, 28, 12, 0, 0, tzinfo=timezone.utc)


MEETING = {"id": 11402, "user_id": 7, "platform": "google_meet", "native_meeting_id": "abc-defg-hij",
           "status": "active", "data": {"leave_times": {"max_wait_for_admission": LIMIT_MS}}}
RUNS = (
    (JOINING, WAITS, ACTIVE, _event("completed", "2026-07-28T10:30:00.000Z", completion_reason="stopped")),
    (JOINING, WAITS, _event("failed", "2026-07-28T10:10:20.000Z", completion_reason="awaiting_admission_timeout")),
)


def older_envelopes() -> bytes:
    out = []
    for run in RUNS:
        sink = LifecycleSink(store=MeetingStore())
        for event in run:
            change = sink.apply_change(event, transition_source=TransitionSource.BOT_CALLBACK)
            out.append(build_status_change_envelope(change))
            out.append(build_status_change_envelope(change, meeting=MEETING))
            for meeting in (None, MEETING):
                typed = build_typed_envelope(change, meeting=meeting)
                if typed is not None and typed["event_type"] != WAITING:
                    out.append(typed)
    return json.dumps(out).encode("utf-8")


OLDER_SHA256 = "73fc4a74a158843e3658a5f42e9b26025dcb659512f2de2fdb7fccae939653f4"


def test_older_events_unchanged_byte_for_byte(monkeypatch):
    monkeypatch.setattr(status_webhook, "datetime", _FixedClock)
    assert hashlib.sha256(older_envelopes()).hexdigest() == OLDER_SHA256
