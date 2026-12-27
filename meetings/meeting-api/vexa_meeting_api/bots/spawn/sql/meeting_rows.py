"""MeetingRows, the Postgres side. `_row_to_dict` is the one shape every Postgres answer of this folder has."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.lifecycle.status import dominant_completion_reason
from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import bot_not_heard, retired_workload
from vexa_meeting_api.bots.spawn.hot_launches import merge_data
from vexa_meeting_api.bots.spawn.ports.meeting_rows import both_heard
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.meeting.tables.stale_requested import stale_requested
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession


def _iso_utc(dt) -> Optional[str]:
    """Serialize a datetime as an unambiguous UTC ISO-8601 string (``…Z``).

    The meeting time columns are naive but hold UTC (the DB session is UTC). Emitting a bare
    ``isoformat()`` yields a zone-less string that a browser's ``new Date()`` parses as LOCAL —
    so the value renders offset by the viewer's UTC offset. Stamping UTC makes clients localize it.
    """
    if dt is None:
        return None
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.isoformat().replace("+00:00", "Z")


def _row_to_dict(m) -> dict:
    return {
        "id": m.id,
        "user_id": m.user_id,
        "platform": m.platform,
        "native_meeting_id": m.platform_specific_id,
        "platform_specific_id": m.platform_specific_id,
        "status": m.status,
        "bot_container_id": m.bot_container_id,
        "start_time": _iso_utc(m.start_time),
        "end_time": _iso_utc(m.end_time),
        "data": m.data if isinstance(m.data, dict) else {},
        "created_at": _iso_utc(m.created_at),
        "updated_at": _iso_utc(m.updated_at),
    }


def _write_failed(m, *, reason, failure_stage, completion_reason, data) -> None:
    """The terminal ``failed`` of a row the caller holds locked (``fail_meeting``)."""
    m.status = "failed"
    merged = dict(m.data) if isinstance(m.data, dict) else {}
    merged.update(dict(data or {}))
    # A PLANNED row cancelled before any bot existed has NO stage — inventing one would
    # claim a spawn that never happened.
    if failure_stage is not None:
        merged["failure_stage"] = failure_stage
    merged["failure_reason"] = reason
    merged["completion_reason"] = dominant_completion_reason(
        completion_reason, stop_requested=bool(merged.get("stop_requested"))
    )
    m.data = merged
    flag_modified(m, "data")
    if m.end_time is None:
        m.end_time = datetime.now(timezone.utc).replace(tzinfo=None)


class SqlMeetingRows:
    """Implements `ports.meeting_rows.MeetingRows`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def find_active(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_(SEAT_STATUSES),
                )
                .order_by(Meeting.created_at.desc())
            )
            m = (await db.execute(stmt)).scalars().first()
            return _row_to_dict(m) if m else None

    async def find_active_rows(self, user_id: int, platform: str, native_meeting_id: str) -> list[dict]:
        """Every non-terminal row for (user, platform, native), newest first — the user-stop's
        eviction set. ``stopping`` is included: it is still non-terminal, and the caller
        de-duplicates on ``data.stop_requested``, not on status."""
        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.notin_(("completed", "failed")),
                )
                .order_by(Meeting.created_at.desc(), Meeting.id.desc())
            )
            return [_row_to_dict(m) for m in (await db.execute(stmt)).scalars().all()]

    async def find_active_rows_bound(
        self,
        platform: str,
        native_meeting_id: str,
        workspace_ids: list[str],
    ) -> list[dict]:
        if not workspace_ids:
            return []
        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.notin_(("completed", "failed")),
                    Meeting.data["workspace_id"].astext.in_(list(workspace_ids)),
                )
                .order_by(Meeting.created_at.desc(), Meeting.id.desc())
            )
            return [_row_to_dict(m) for m in (await db.execute(stmt)).scalars().all()]

    async def find_latest(self, user_id: int, platform: str, native_meeting_id: str) -> Optional[dict]:
        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc(), Meeting.id.desc())
            )
            m = (await db.execute(stmt)).scalars().first()
            return _row_to_dict(m) if m else None

    async def find_by_container(self, *, bot_container_id: str) -> Optional[dict]:
        """The meeting + latest session for a workload id — used by the runtime callback (CC5) to drive a
        synthetic ``failed`` for a workload that died before the bot reported. ``{meeting_id, status,
        session_uid, stop_requested}`` or ``None``.

        ``stop_requested`` carries the user's intent so the synthetic terminal can tell a bot the USER
        abandoned from one that timed out on its own — the two earn different completion reasons, and
        only the latter may be retried."""
        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting.id, Meeting.status, Meeting.data).where(
                        Meeting.bot_container_id == bot_container_id
                    )
                )
            ).first()
            if row is None:
                return None
            mid, status, data = row
            sid = (
                await db.execute(
                    select(MeetingSession.session_uid)
                    .where(MeetingSession.meeting_id == mid)
                    .order_by(MeetingSession.id.desc())
                )
            ).scalars().first()
            return {
                "meeting_id": mid,
                "status": status,
                "session_uid": sid,
                "stop_requested": bool((data or {}).get("stop_requested")),
                "respawn_retired": retired_workload(data if isinstance(data, dict) else {}, bot_container_id),
            }

    async def get_meeting(self, meeting_id: int) -> Optional[dict]:
        async with self._session_factory() as db:
            m = (
                await db.execute(select(Meeting).where(Meeting.id == meeting_id))
            ).scalars().first()
            return _row_to_dict(m) if m else None

    async def create_meeting(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
    ) -> dict:
        async with self._session_factory() as db:
            m = Meeting(
                user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                status="requested", data=dict(data or {}),
            )
            db.add(m)
            await db.commit()
            await db.refresh(m)
            return _row_to_dict(m)

    async def set_bot_container(self, *, meeting_id: int, bot_container_id: str) -> dict:
        async with self._session_factory() as db:
            m = (
                await db.execute(select(Meeting).where(Meeting.id == meeting_id))
            ).scalars().first()
            m.bot_container_id = bot_container_id
            # updated_at is set server-side by the column's onupdate=func.now() (main's pattern);
            # never write a tz-aware Python datetime into the naive column (asyncpg DataError).
            await db.commit()
            await db.refresh(m)
            return _row_to_dict(m)

    async def note_start(self, *, bot_container_id: str, heard: str) -> Optional[dict]:
        async with self._session_factory() as db:
            m = (await db.execute(select(Meeting).where(
                Meeting.bot_container_id == bot_container_id).with_for_update())).scalars().first()
            if m is None or not bot_not_heard(m.status, m.data):
                return None
            data = dict(m.data) if isinstance(m.data, dict) else {}
            both = both_heard(data, bot_container_id, heard)
            m.data = data
            flag_modified(m, "data")
            flag_modified(m, "updated_at")     # as it was: the row's grace runs from its start
            session_uid = (await db.execute(
                select(MeetingSession.session_uid).where(MeetingSession.meeting_id == m.id)
                .order_by(MeetingSession.id.desc()).limit(1)
            )).scalar()
            out = {"meeting_id": m.id, "session_uid": session_uid, "both": both}
            await db.commit()
            return out

    async def fail_meeting(
        self,
        *,
        meeting_id: int,
        reason: str,
        failure_stage: Optional[str] = "requested",
        completion_reason: str = "start_failed",
        data: Optional[dict] = None,
        only_if: Optional[Callable[[str, Optional[dict]], bool]] = None,
        unstarted_only: bool = False,
        workload: Optional[str] = None,
    ) -> Optional[dict]:
        """Mark a meeting ``failed`` BY ID (no session needed) — the spawn-time failure path.

        A workload dead on arrival (runtime ``start_failed``) is refused BEFORE the ``MeetingSession``
        exists, so the session-keyed ``update_meeting_status`` cannot reach the row; this fails it
        directly, stamping the reason into ``data`` so ``GET /meetings`` and the terminal show WHY
        instead of leaving a ``requested`` row for the 5-minute reaper to flip reason-less. Row-locked;
        a missing row is a no-op."""
        async with self._session_factory() as db:
            m = (
                await db.execute(select(Meeting).where(Meeting.id == meeting_id).with_for_update())
            ).scalars().first()
            if m is None or (only_if is not None and not only_if(m.status, m.data)):
                return None
            if unstarted_only:
                # One that names a workload is also asked for its age: no start on its way has that shape.
                where = [Meeting.id == meeting_id, stale_requested(aged=workload is not None)]
                if (m.bot_container_id or None) != workload or (
                        await db.execute(select(Meeting.id).where(*where))).first() is None:
                    return None
            _write_failed(m, reason=reason, failure_stage=failure_stage,
                          completion_reason=completion_reason, data=data)
            await db.commit()
            await db.refresh(m)
            return _row_to_dict(m)

    async def merge_meeting_data(self, meeting_id: int, patch: dict, *, quiet: bool = False,
                                 only_if: Optional[dict] = None) -> bool:
        """Merge ``patch`` into ``meeting.data`` (a ``None`` value REMOVES the key) — the sweep's
        error/backoff stamping primitive. Row-locked; a missing row is a no-op. ``quiet`` leaves
        ``updated_at`` as it was. ``only_if``: nothing is written unless ``data`` still holds these values.
        Whether it was written."""
        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id).with_for_update()
            )).scalars().first()
            if meeting is None:
                return False
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if any(data.get(key) != value for key, value in (only_if or {}).items()):
                return False
            meeting.data = merge_data(data, patch)
            flag_modified(meeting, "data")
            if quiet and meeting.updated_at is not None:
                flag_modified(meeting, "updated_at")     # written as it is, so onupdate does not move it
            await db.commit()
            return True
