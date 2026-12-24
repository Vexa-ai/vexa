"""What a person reads when a calendar sync fails: a feed that cannot be read is said to be the feed's fault, and a
fault of ours is said to be ours and is logged."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import vexa_meeting_api.schedule.calendar_sync.runner as runner
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

NOW = datetime(2026, 7, 8, 12, 0, 0, tzinfo=timezone.utc)
CFG = {"user_id": 7, "ics_url": "https://calendar.example/f.ics", "auto_join": True}
FEED = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//t//EN\r\nBEGIN:VEVENT\r\nUID:uid-1\r\nSUMMARY:Standup\r\n"
        "DTSTART:20260708T150000Z\r\nDTEND:20260708T153000Z\r\nLOCATION:https://meet.google.com/abc-defg-hij\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n")


def fed(monkeypatch, text: str) -> None:
    async def fetch(_url, client=None):
        return text, None
    monkeypatch.setattr(runner, "fetch_ics", fetch)


async def nowhere(_user):
    return None


async def test_a_feed_that_is_not_a_calendar_is_said_to_be_unreadable(monkeypatch, caplog):
    fed(monkeypatch, "this is no calendar")
    stamp = await runner.run_user_sync(InMemoryTranscriptStore(), CFG, now=NOW, writable_of=nowhere)
    assert stamp["last_error"] == runner.UNREADABLE_FEED


async def test_a_fault_of_ours_is_not_blamed_on_the_feed_and_is_logged(monkeypatch, caplog):
    fed(monkeypatch, FEED)

    class Broken(InMemoryTranscriptStore):
        async def list_meetings(self, *a, **k):
            raise ConnectionError("database gone")

    with caplog.at_level("ERROR"):
        stamp = await runner.run_user_sync(Broken(), CFG, now=NOW, writable_of=nowhere)
    assert stamp["last_error"] == runner.FAILED_ON_OUR_SIDE
    assert len([r for r in caplog.records if r.levelname == "ERROR"]) == 1


async def test_a_failed_live_update_after_the_sync_keeps_its_counts(monkeypatch, caplog):
    fed(monkeypatch, FEED)

    async def publish(_user, _entry):
        raise ConnectionError("redis gone")

    with caplog.at_level("WARNING"):
        stamp = await runner.run_user_sync(InMemoryTranscriptStore(), CFG, now=NOW, writable_of=nowhere,
                                           publish=publish)
    assert stamp["last_error"] is None and stamp["counts"]["created"] == 1
    assert len([r for r in caplog.records if r.levelname == "WARNING"]) == 1
