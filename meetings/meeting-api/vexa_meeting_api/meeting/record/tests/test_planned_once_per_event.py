"""A calendar's event is planned once: a second create for the same calendar and event uid, with
or without a link, is refused while the first row is not ended. Over the in-memory store; the same
rule over the real SQL is `tests/postgres/test_planned_once_per_event.py`."""
from __future__ import annotations

import asyncio

from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER = 7
AT = "2026-07-10T15:00:00Z"


def _source(calendar_id):
    return {"id": calendar_id, "name": "Work", "uid": "evt-1"}


def _create(store, calendar_id="cal-1", uid="evt-1"):
    return store.create_planned_meeting(
        USER, platform="unknown", native_meeting_id=None, title="Standup", scheduled_at=AT,
        calendar_uid=uid, calendar_source=_source(calendar_id))


def _rows(store):
    return [m for m in store._meetings.values() if (m.get("data") or {}).get("calendar_uid") == "evt-1"]


def test_a_second_create_for_one_calendar_event_without_a_link_is_a_duplicate():
    store = InMemoryTranscriptStore()

    async def go():
        return await asyncio.gather(_create(store), _create(store))
    first, second = asyncio.run(go())
    assert "id" in first and second == {"error": "duplicate"}
    assert len(_rows(store)) == 1


def test_the_same_event_uid_in_another_calendar_or_after_the_row_ended_is_planned():
    store = InMemoryTranscriptStore()
    first = asyncio.run(_create(store))
    assert "id" in asyncio.run(_create(store, calendar_id="cal-2"))
    store._meetings[first["id"]]["status"] = "completed"
    assert "id" in asyncio.run(_create(store))
