"""The tables a meeting lives in, declared once for the two services that touch them."""
from vexa_shared.meeting_tables.models import Base, Meeting, MeetingSession, Transcription

__all__ = ["Base", "Meeting", "MeetingSession", "Transcription"]
