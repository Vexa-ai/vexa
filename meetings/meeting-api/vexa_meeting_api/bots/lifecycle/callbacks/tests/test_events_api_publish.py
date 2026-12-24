"""A start or an end that the events API did not take leaves one warning, where an events API is configured."""
from __future__ import annotations

import asyncio
import json

import pytest

from vexa_meeting_api.bots.lifecycle.callbacks import announce
from vexa_meeting_api.events import bus

ROW = {"id": 5}


def _typed(event_type: str) -> dict:
    return {"event_type": event_type, "data": {"meeting": {
        "id": 5, "user_id": 2, "native_meeting_id": "abc-defg-hij", "platform": "google_meet",
        "completion_reason": "stopped"}}}


def _warnings(out: str) -> list[dict]:
    lines = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
    return [line for line in lines if line.get("event") == "events_api_publish_failed"]


async def _refused(*args, **kwargs) -> bool:
    return False


async def _taken(*args, **kwargs) -> bool:
    return True


@pytest.mark.parametrize("event_type", ["meeting.started", "meeting.completed"])
def test_a_refused_publish_writes_one_warning(monkeypatch, capsys, event_type):
    monkeypatch.setenv("VEXA_FLOWS_API_URL", "http://events.invalid")
    monkeypatch.setattr(bus, "publish_meeting_started", _refused)
    monkeypatch.setattr(bus, "publish_meeting_completed", _refused)
    capsys.readouterr()
    asyncio.run(announce._publish_to_events_api(_typed(event_type), ROW))
    warned = _warnings(capsys.readouterr().out)
    assert len(warned) == 1
    assert warned[0]["level"] == "warning" and warned[0]["meeting_id"] == "5"
    assert warned[0]["fields"] == {"event_type": event_type}


def test_a_taken_publish_writes_nothing(monkeypatch, capsys):
    monkeypatch.setenv("VEXA_FLOWS_API_URL", "http://events.invalid")
    monkeypatch.setattr(bus, "publish_meeting_started", _taken)
    capsys.readouterr()
    asyncio.run(announce._publish_to_events_api(_typed("meeting.started"), ROW))
    assert _warnings(capsys.readouterr().out) == []


def test_no_events_api_configured_writes_nothing(monkeypatch, capsys):
    monkeypatch.delenv("VEXA_FLOWS_API_URL", raising=False)
    monkeypatch.setattr(bus, "publish_meeting_started", _refused)
    capsys.readouterr()
    asyncio.run(announce._publish_to_events_api(_typed("meeting.started"), ROW))
    assert _warnings(capsys.readouterr().out) == []
