"""StatusBySession, the Postgres side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import exc, func, select
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.spawn.run_facts import with_run_facts
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession, Transcription


class SqlStatusBySession:
    """Implements `ports.status_by_session.StatusBySession`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def get_status_by_session(self, *, session_uid: str) -> Optional[str]:
        async with self._session_factory() as db:
            sess = (
                await db.execute(select(MeetingSession).where(MeetingSession.session_uid == session_uid))
            ).scalars().first()
            if sess is None:
                return None
            status = (
                await db.execute(select(Meeting.status).where(Meeting.id == sess.meeting_id))
            ).scalars().first()
            return status

    async def get_lifecycle_state_by_session(self, *, session_uid: str) -> Optional[dict]:
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting.status, Meeting.data, Meeting.user_id)
                    .join(MeetingSession, MeetingSession.meeting_id == Meeting.id)
                    .where(MeetingSession.session_uid == session_uid)
                )
            ).first()
            if row is None:
                return None
            return {
                "status": row.status,
                "data": dict(row.data) if isinstance(row.data, dict) else {},
                "user_id": row.user_id,
            }

    async def update_meeting_status(
        self,
        *,
        session_uid: str,
        status: str,
        completion_reason: Optional[str] = None,
        failure_stage: Optional[str] = None,
        data: Optional[dict] = None,
        only_from: Optional[str] = None,
        only_over: Optional[Callable[[Optional[str]], bool]] = None,
    ) -> Optional[dict]:
        """Raises `ConnectionError` when the database could not be reached, and what the database raises when
        it refused the write."""
        try:
            return await self._update_meeting_status(
                session_uid=session_uid, status=status, completion_reason=completion_reason,
                failure_stage=failure_stage, data=data, only_from=only_from, only_over=only_over)
        except (OSError, exc.OperationalError, exc.InterfaceError, exc.TimeoutError) as e:
            raise ConnectionError("the meeting store could not be reached") from e
        except exc.DBAPIError as e:
            if e.connection_invalidated:
                raise ConnectionError("the meeting store could not be reached") from e
            raise

    async def _update_meeting_status(
        self,
        *,
        session_uid: str,
        status: str,
        completion_reason: Optional[str],
        failure_stage: Optional[str],
        data: Optional[dict],
        only_from: Optional[str],
        only_over: Optional[Callable[[Optional[str]], bool]],
    ) -> Optional[dict]:
        async with self._session_factory() as db:
            sess = (
                await db.execute(select(MeetingSession).where(MeetingSession.session_uid == session_uid))
            ).scalars().first()
            if sess is None:
                return  # unknown session (e.g. a self-host bot) — nothing to persist
            m = (
                await db.execute(select(Meeting).where(Meeting.id == sess.meeting_id).with_for_update())
                # FOR UPDATE: db-writer/recordings/docs all lock before read-modify-write of data
                # JSONB; without it a concurrent db-writer merge commit is clobbered (#53 review).
            ).scalars().first()
            if m is None or (only_from is not None and m.status != only_from):
                return
            if only_over is not None and not only_over(m.status):
                return
            m.status = status
            merged = dict(m.data) if isinstance(m.data, dict) else {}
            if completion_reason is not None:
                merged["completion_reason"] = completion_reason
            if failure_stage is not None:
                merged["failure_stage"] = failure_stage
            merged = with_run_facts(merged, data)
            if status in ("completed", "failed"):
                # Delivery marker (#807): `completed` alone means "the bot exited cleanly" — it says
                # nothing about whether a transcript exists. Persisting the segment count at the
                # terminal transition makes completed-but-empty meetings (roughly half of hosted
                # completions) queryable and alertable instead of indistinguishable from successes.
                merged["segments_captured"] = (
                    await db.execute(
                        select(func.count()).select_from(Transcription).where(Transcription.meeting_id == m.id)
                    )
                ).scalar() or 0
            m.data = merged
            flag_modified(m, "data")
            # Naive UTC into the naive time columns (tz-aware → asyncpg DataError, per set_bot_container).
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            if status == "active" and m.start_time is None:
                m.start_time = now
            if status in ("completed", "failed") and m.end_time is None:
                m.end_time = now
            await db.commit()
            # Refresh BEFORE _row_to_dict: `updated_at` has a server-side onupdate, so it is expired
            # post-commit; reading it in _row_to_dict would trigger implicit async IO (MissingGreenlet).
            # The other write adapters (create_meeting/set_bot_container/reopen) follow the same pattern.
            await db.refresh(m)
            # Return the updated row so the lifecycle callback can deliver the per-user webhook from
            # meeting.data (and the stop route gets a clean dict) without a second query.
            return _row_to_dict(m)
