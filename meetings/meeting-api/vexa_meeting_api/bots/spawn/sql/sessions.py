"""Sessions, the Postgres side."""
from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select

from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession, new_session
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES


class SqlSessions:
    """Implements `ports.sessions.Sessions`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def create_session(self, *, meeting_id: int, session_uid: str) -> None:
        async with self._session_factory() as db:
            db.add(new_session(meeting_id, session_uid))
            await db.commit()

    async def list_sessions(self, *, meeting_id: int) -> list:
        async with self._session_factory() as db:
            stmt = (
                select(MeetingSession.session_uid)
                .where(MeetingSession.meeting_id == meeting_id)
                .order_by(MeetingSession.session_start_time.asc(), MeetingSession.id.asc())
            )
            return [r for (r,) in (await db.execute(stmt)).all()]

    async def list_running_sessions(self) -> list[tuple[str, int]]:
        async with self._session_factory() as db:
            newest = (
                select(func.max(MeetingSession.id))
                .join(Meeting, Meeting.id == MeetingSession.meeting_id)
                .where(Meeting.status.in_(sorted(BOT_RUNNING_STATUSES)))
                .group_by(MeetingSession.meeting_id)
            )
            stmt = select(MeetingSession.session_uid, MeetingSession.meeting_id).where(MeetingSession.id.in_(newest))
            return [(uid, mid) for uid, mid in (await db.execute(stmt)).all()]

    async def is_newest_session(self, *, session_uid: str) -> Optional[bool]:
        async with self._session_factory() as db:
            sess = (await db.execute(
                select(MeetingSession.id, MeetingSession.meeting_id).where(MeetingSession.session_uid == session_uid)
            )).first()
            if sess is None:
                return None
            newest = (await db.execute(
                select(func.max(MeetingSession.id)).where(MeetingSession.meeting_id == sess.meeting_id)
            )).scalar_one()
            return newest == sess.id

    async def get_meeting_by_session(self, *, session_uid: str) -> Optional[dict]:
        """The meeting a session belongs to, plus its LATEST session uid (``latest_session_uid``) — the
        Meet respawn decision (lifecycle/meet_respawn/decision.py) acts only on the newest bot's report."""
        async with self._session_factory() as db:
            m = (
                await db.execute(
                    select(Meeting)
                    .join(MeetingSession, MeetingSession.meeting_id == Meeting.id)
                    .where(MeetingSession.session_uid == session_uid)
                )
            ).scalars().first()
            if m is None:
                return None
            latest = (
                await db.execute(
                    select(MeetingSession.session_uid)
                    .where(MeetingSession.meeting_id == m.id)
                    .order_by(MeetingSession.id.desc())
                )
            ).scalars().first()
            return {**_row_to_dict(m), "latest_session_uid": latest}
