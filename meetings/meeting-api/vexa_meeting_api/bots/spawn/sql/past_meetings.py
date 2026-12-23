"""PastMeetings, the Postgres side."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select

from vexa_meeting_api.bots.spawn.room_memory import HISTORY_LIMIT
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _iso_utc
from vexa_meeting_api.meeting.tables.models import Meeting, Transcription


class SqlPastMeetings:
    """Implements `ports.past_meetings.PastMeetings`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def room_history(self, platform: str, native_meeting_id: str, since: datetime) -> list:
        """Every person's meetings of one room created at or after ``since``, newest first, at most
        room_memory.HISTORY_LIMIT (bot_spawn/room_memory.py reads only their join outcomes)."""
        # Only the fields the verdict reads (never every person's whole `data`).
        async with self._session_factory() as db:
            stmt = (
                select(
                    Meeting.status, Meeting.start_time, Meeting.end_time, Meeting.updated_at,
                    Meeting.data["meet_respawn"]["attempts"].label("attempts"),
                    Meeting.data["auth_userdata_path"].astext.label("auth_userdata_path"),
                    Meeting.data["completion_reason"].astext.label("completion_reason"),
                )
                .where(
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.created_at >= since.replace(tzinfo=None),
                )
                .order_by(Meeting.created_at.desc(), Meeting.id.desc())
                .limit(HISTORY_LIMIT)
            )
            return [{
                "status": r.status, "start_time": _iso_utc(r.start_time), "end_time": _iso_utc(r.end_time),
                "updated_at": _iso_utc(r.updated_at),
                "data": {"meet_respawn": {"attempts": r.attempts if isinstance(r.attempts, list) else []},
                         "auth_userdata_path": r.auth_userdata_path, "completion_reason": r.completion_reason},
            } for r in (await db.execute(stmt)).all()]

    async def recent_transcript_languages(self, user_id: int, meetings: int = 10) -> dict:
        """``{language: segment count}`` over this person's last ``meetings`` completed meetings —
        the history tier of transcription-language.v1."""
        async with self._session_factory() as db:
            recent = (
                select(Meeting.id)
                .where(Meeting.user_id == user_id, Meeting.status == "completed")
                .order_by(Meeting.created_at.desc(), Meeting.id.desc())
                .limit(int(meetings))
                .subquery()
            )
            stmt = (
                select(Transcription.language, func.count())
                .where(Transcription.meeting_id.in_(select(recent.c.id)),
                       Transcription.language.isnot(None))
                .group_by(Transcription.language)
            )
            return {str(lang): int(n) for lang, n in (await db.execute(stmt)).all() if lang}
