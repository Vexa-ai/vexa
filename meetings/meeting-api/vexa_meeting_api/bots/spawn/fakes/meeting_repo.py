"""InMemoryMeetingRepo: every stand-in of this folder joined over one MeetingTable."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.fakes.admission_queue import InMemoryAdmissionQueue
from vexa_meeting_api.bots.spawn.fakes.hot_launches import InMemoryHotLaunches
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import InMemoryMeetingRows, MeetingTable
from vexa_meeting_api.bots.spawn.fakes.past_meetings import InMemoryPastMeetings
from vexa_meeting_api.bots.spawn.fakes.seats import InMemorySeats
from vexa_meeting_api.bots.spawn.fakes.service_authority import InMemoryServiceAuthority
from vexa_meeting_api.bots.spawn.fakes.sessions import InMemorySessions
from vexa_meeting_api.bots.spawn.fakes.signed_in_profile import InMemorySignedInProfile
from vexa_meeting_api.bots.spawn.fakes.status_by_session import InMemoryStatusBySession
from vexa_meeting_api.bots.spawn.fakes.sweep_listings import InMemorySweepListings


class InMemoryMeetingRepo(
    InMemoryMeetingRows,
    InMemorySeats,
    InMemoryAdmissionQueue,
    InMemorySessions,
    InMemoryStatusBySession,
    InMemorySweepListings,
    InMemoryServiceAuthority,
    InMemoryHotLaunches,
    InMemorySignedInProfile,
    InMemoryPastMeetings,
):
    """`ports.MeetingRepo` with no database. A test reads `sessions` and `reopened`, and moves a
    meeting with `set_status`."""

    def __init__(self) -> None:
        self._table = MeetingTable()

    @property
    def _meetings(self) -> dict[int, dict]:
        """The rows by id. Another stand-in may be given the same dict: one table, two ports."""
        return self._table.meetings

    @_meetings.setter
    def _meetings(self, rows: dict[int, dict]) -> None:
        self._table.meetings = rows

    @property
    def sessions(self) -> list[dict]:
        """Every session written, of every meeting."""
        return self._table.sessions

    @property
    def reopened(self) -> list[int]:
        """Meeting ids a continued run reused."""
        return self._table.reopened

    def set_status(self, meeting_id: int, status: str) -> None:
        """Move a meeting as its bot would: into the meeting, or to its end. Not part of the port."""
        self._table.meetings[meeting_id]["status"] = status
