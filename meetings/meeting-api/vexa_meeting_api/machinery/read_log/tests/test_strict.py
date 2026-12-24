"""A read whose row cannot be written: served and reported, or refused when the operator chose so."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from vexa_meeting_api.machinery.infra import metrics
from vexa_meeting_api.machinery.read_log import LIVE, TRANSCRIPT, Reader, ReadLog, What
from vexa_meeting_api.machinery.read_log import record
from vexa_meeting_api.machinery.read_log.fakes import InMemoryReadRows
from vexa_meeting_api.machinery.read_log.tests.whole_app import MEETING, World

URL = f"/transcripts/by-id/{MEETING}"


@pytest.fixture
def reported(monkeypatch):
    lines, counted = [], []
    monkeypatch.setattr(record, "log_event", lambda event, **kw: lines.append((event, kw)))
    monkeypatch.setattr(metrics.READ_LOG_FAILURES, "inc", lambda *labels: counted.append(labels))
    return lines, counted


@pytest.mark.parametrize("strict,status", [(False, 200), (True, 503)])
def test_a_row_that_cannot_be_written(reported, strict, status):
    world = World(strict=strict)
    world.rows.fails = ConnectionError("postgresql://user:planted-password@db is down")
    answer = world.ask("GET", URL)
    assert answer.status_code == status
    lines, counted = reported
    ((event, said),) = lines
    assert event == "read_log_write_failed" and said["level"] == "error"
    assert said["fields"]["refused"] is strict and counted == [("transcript",)]
    assert "planted-password" not in str(lines) + answer.text
    if strict:
        assert answer.json()["detail"]["code"] == "read_log_unavailable" and "segments" not in answer.text


def test_strict_serves_a_read_that_is_written():
    world = World(strict=True)
    assert world.ask("GET", URL).status_code == 200 and len(world.written()) == 1


def test_a_database_that_does_not_answer_counts_as_a_failure(reported):
    class Hangs(InMemoryReadRows):
        async def add(self, rows):
            await asyncio.sleep(60)

    log = ReadLog(Hangs(), enabled=True, timeout_s=0.01)
    asyncio.run(log.record_read(Reader(7), TRANSCRIPT, What(1)))
    assert reported[0][0][1]["fields"]["error"] == "TimeoutError"


def test_a_piece_whose_row_failed_is_tried_again_with_the_next_piece(reported):
    world = World()
    path = f"/recordings/{world.recording}"
    world.rows.fails = ConnectionError()
    world.ask("GET", path)
    world.rows.fails = None
    world.ask("GET", path)
    world.ask("GET", path)
    assert len(world.written()) == 1


def test_a_read_that_never_rests_has_a_row_for_each_day():
    """Its first row may pass its age while the read goes on."""
    rows, evening = InMemoryReadRows(), datetime(2026, 12, 24, 23, 50, tzinfo=timezone.utc)
    log = ReadLog(rows, enabled=True, keep_days=1)

    async def follow():
        for minutes in range(0, 60, 5):
            await log.record_read(Reader(7), LIVE, What(1), evening + timedelta(minutes=minutes))

    asyncio.run(follow())
    assert [r["read_at"].day for r in rows.stored] == [24, 25]
