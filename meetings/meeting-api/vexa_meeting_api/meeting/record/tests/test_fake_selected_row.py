"""The in-memory store picks the row a write names by id under the ownership rule the SQL store uses.

A room's meeting is keyed to an account but owned by nobody's person (``share_access.owns``), so a
write that names it by row id finds no row, in the fake as in SQL.
"""
from __future__ import annotations

import asyncio

from vexa_meeting_api.meeting.sharing.access_list import ROOM_PRINCIPAL
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

USER, PLAT, NATIVE = 7, "google_meet", "abc-defg-hij"


def test_a_write_by_row_id_to_a_rooms_meeting_finds_no_row():
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NATIVE, status="idle",
                             data={ROOM_PRINCIPAL: {"principal": 99}})
    assert asyncio.run(store.set_intent(USER, PLAT, NATIVE, "idle", meeting_id=mid)) is None


def test_a_write_by_row_id_to_ones_own_meeting_still_finds_it():
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(user_id=USER, platform=PLAT, native_meeting_id=NATIVE, status="scheduled")
    assert asyncio.run(store.set_intent(USER, PLAT, NATIVE, "idle", meeting_id=mid))["status"] == "idle"
