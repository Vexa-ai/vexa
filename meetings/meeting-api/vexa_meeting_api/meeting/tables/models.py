"""This service's names for its tables. The columns and indexes are declared once, in
``vexa_shared.meeting_tables``, because Identity's schema step still creates them."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import case, event, exists, func, inspect

from vexa_shared.meeting_tables import (Base, LegalHold, Meeting, MeetingSession, RetentionPolicy,
                                        Transcription)

__all__ = ["Base", "LegalHold", "Meeting", "MeetingSession", "RetentionPolicy", "Transcription",
           "new_session"]


def new_session(meeting_id: int, session_uid: str) -> MeetingSession:
    """A ``MeetingSession`` starting now, not yet stored: the caller adds it in its own transaction."""
    return MeetingSession(
        meeting_id=meeting_id,
        session_uid=session_uid,
        session_start_time=datetime.now(timezone.utc),
    )


@event.listens_for(Meeting, "before_update")
def _keep_the_age_of_a_start(mapper, connection, m) -> None:
    """The row's age is judged by ``updated_at``, the time of its start. A write that leaves it
    ``requested`` (a title, a calendar's event, a sweep's mark) does not renew that time."""
    columns = inspect(m).attrs
    if m.status != "requested" or columns.status.history.has_changes() or columns.updated_at.history.added:
        return
    m.updated_at = case(
        (exists().where(MeetingSession.meeting_id == Meeting.id), func.now()),
        else_=func.coalesce(Meeting.updated_at, func.now()))
