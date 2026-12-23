"""This service's names for its tables. The columns and indexes are declared once, in
``vexa_shared.meeting_tables``, because Identity's schema step still creates them."""
from __future__ import annotations

from datetime import datetime, timezone

from vexa_shared.meeting_tables import Base, Meeting, MeetingSession, Transcription

__all__ = ["Base", "Meeting", "MeetingSession", "Transcription", "new_session"]


def new_session(meeting_id: int, session_uid: str) -> MeetingSession:
    """A ``MeetingSession`` starting now, not yet stored: the caller adds it in its own transaction."""
    return MeetingSession(
        meeting_id=meeting_id,
        session_uid=session_uid,
        session_start_time=datetime.now(timezone.utc),
    )
