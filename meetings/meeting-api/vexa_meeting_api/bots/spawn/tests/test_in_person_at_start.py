"""A voice note keeps, from its start, whether its owner had recording in a room switched on then.

The voices of a note are told apart only when the setting was on while it was recorded (outputs/transcribe/voices.py):
switching it on later does not reach notes recorded before.
"""
from __future__ import annotations

import pytest

from vexa_meeting_api.bots.spawn import bot_context
from vexa_meeting_api.bots.spawn.fakes import InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.tests.test_hot_max_active import _start

IN_PERSON = "in-person.v1"


def _asked(value):
    asked = []

    async def in_person_of(user_id):
        asked.append(user_id)
        return value

    return in_person_of, asked


@pytest.mark.parametrize("value, kept", [(IN_PERSON, IN_PERSON), ("", None), (None, None)])
async def test_a_voice_note_keeps_the_setting_it_started_under(monkeypatch, value, kept):
    monkeypatch.setenv("VEXA_FEATURES", "room_voices")
    reader, asked = _asked(value)
    monkeypatch.setattr(bot_context, "in_person_of", reader)
    repo = InMemoryMeetingRepo()
    _, meeting = await _start(platform="voice_note", native="note-1", repo=repo)
    assert asked and repo._meetings[meeting["id"]]["data"]["voice_note"].get("in_person") == kept


async def test_other_meetings_and_a_deployment_without_voices_do_not_ask(monkeypatch):
    reader, asked = _asked(IN_PERSON)
    monkeypatch.setattr(bot_context, "in_person_of", reader)
    monkeypatch.setenv("VEXA_FEATURES", "room_voices")
    await _start()
    monkeypatch.setenv("VEXA_FEATURES", "all")
    repo = InMemoryMeetingRepo()
    _, meeting = await _start(platform="voice_note", native="note-2", repo=repo)
    assert asked == [] and "in_person" not in repo._meetings[meeting["id"]]["data"]["voice_note"]
