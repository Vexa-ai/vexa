"""The tables a meeting lives in, declared once for the two services that touch them."""
from vexa_shared.meeting_tables.index_texts import (LISTED_FIRST_STATUSES, MEETING_EVENT_TIME_SQL,
                                                    TERMINAL_STATUSES, listed_first_sql,
                                                    not_terminal_sql)
from vexa_shared.meeting_tables.models import (Base, LegalHold, Meeting, MeetingSession, RetentionPolicy,
                                               Transcription)

__all__ = [
    "Base", "LISTED_FIRST_STATUSES", "LegalHold", "MEETING_EVENT_TIME_SQL", "Meeting", "MeetingSession",
    "RetentionPolicy", "TERMINAL_STATUSES", "Transcription", "listed_first_sql", "not_terminal_sql",
]
