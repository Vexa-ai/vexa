"""SqlAlchemyMeetingRepo: every Postgres side of this folder joined over one session factory."""
from __future__ import annotations

from vexa_meeting_api.bots.spawn.sql.admission_queue import SqlAdmissionQueue
from vexa_meeting_api.bots.spawn.sql.hot_launches import SqlHotLaunches
from vexa_meeting_api.bots.spawn.sql.meeting_rows import SqlMeetingRows
from vexa_meeting_api.bots.spawn.sql.past_meetings import SqlPastMeetings
from vexa_meeting_api.bots.spawn.sql.seats import SqlSeats
from vexa_meeting_api.bots.spawn.sql.service_authority import SqlServiceAuthority
from vexa_meeting_api.bots.spawn.sql.sessions import SqlSessions
from vexa_meeting_api.bots.spawn.sql.signed_in_profile import SqlSignedInProfile
from vexa_meeting_api.bots.spawn.sql.status_by_session import SqlStatusBySession
from vexa_meeting_api.bots.spawn.sql.sweep_listings import SqlSweepListings


class SqlAlchemyMeetingRepo(
    SqlMeetingRows,
    SqlSeats,
    SqlAdmissionQueue,
    SqlSessions,
    SqlStatusBySession,
    SqlSweepListings,
    SqlServiceAuthority,
    SqlHotLaunches,
    SqlSignedInProfile,
    SqlPastMeetings,
):
    """`ports.MeetingRepo` over a SQLAlchemy async `session_factory` (tables `meetings`, `meeting_sessions`)."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory
