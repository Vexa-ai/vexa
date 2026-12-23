"""The tables a meeting lives in, and the words for the state of a row.

A ``MeetingSession`` is one bot connection to a meeting; a meeting has one per launch.
"""
from vexa_meeting_api.meeting.tables.models import Base, Meeting, MeetingSession, Transcription, new_session
from vexa_meeting_api.meeting.tables.stale_requested import REQUESTED_STALE_S, stale_requested
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES, PRE_ACTIVE_STATUSES

__all__ = [
    "BOT_RUNNING_STATUSES",
    "Base",
    "Meeting",
    "MeetingSession",
    "PRE_ACTIVE_STATUSES",
    "REQUESTED_STALE_S",
    "Transcription",
    "new_session",
    "stale_requested",
]
