"""SignedInProfile, the Postgres side."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import and_, func, or_, select

from vexa_meeting_api.bots.spawn.ports.meeting_rows import WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _iso_utc, _row_to_dict
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES, REQUESTED_STALE_S, WAITING_FOR_HELP


def holds_sign_in():
    """The SQL condition on ``Meeting`` for a row whose bot may still use the stored sign-in it names. A row
    waiting for help holds it only while it has changed within ``REQUESTED_STALE_S``: one left there with no
    bot to end it does not hold the sign-in for good."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=REQUESTED_STALE_S)
    return or_(Meeting.status.in_(tuple(sorted(BOT_RUNNING_STATUSES - set(WAITING_FOR_HELP)))),
               and_(Meeting.status.in_(WAITING_FOR_HELP), Meeting.updated_at > cutoff),
               Meeting.data.has_key(WORKLOAD_LEFT))


class SqlSignedInProfile:
    """Implements `ports.signed_in_profile.SignedInProfile`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def find_active_by_userdata(self, userdata_s3_path: str) -> Optional[dict]:
        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    holds_sign_in(),
                    Meeting.data["auth_userdata_path"].astext == userdata_s3_path,
                )
                .order_by(Meeting.created_at.desc())
            )
            m = (await db.execute(stmt)).scalars().first()
            return _row_to_dict(m) if m else None

    async def count_active_by_userdata(
        self,
        userdata_s3_path: str,
        exclude_meeting_id: Optional[int] = None,
    ) -> int:
        async with self._session_factory() as db:
            stmt = (
                select(func.count())
                .select_from(Meeting)
                .where(
                    holds_sign_in(),
                    Meeting.data["auth_userdata_path"].astext == userdata_s3_path,
                )
            )
            if exclude_meeting_id is not None:
                stmt = stmt.where(Meeting.id != exclude_meeting_id)
            return int((await db.execute(stmt)).scalar() or 0)

    async def latest_auth_session(self, userdata_s3_path: str) -> Optional[dict]:
        async with self._session_factory() as db:
            stmt = (
                select(MeetingSession.session_uid, Meeting.id, Meeting.status, Meeting.end_time,
                       Meeting.updated_at)
                .join(Meeting, MeetingSession.meeting_id == Meeting.id)
                .where(Meeting.data["auth_userdata_path"].astext == userdata_s3_path)
                .order_by(MeetingSession.session_start_time.desc(), MeetingSession.id.desc())
                .limit(1)
            )
            row = (await db.execute(stmt)).first()
            if row is None:
                return None
            return {
                "meeting_id": row.id,
                "session_uid": row.session_uid,
                "status": row.status,
                "end_time": _iso_utc(row.end_time),
                "updated_at": _iso_utc(row.updated_at),
            }
