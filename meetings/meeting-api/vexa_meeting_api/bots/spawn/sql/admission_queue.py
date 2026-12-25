"""AdmissionQueue, the Postgres side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.spawn.errors import (
    DuplicateMeeting, MaxBotsExceeded, MeetingStopped, RoomStillLeaving, stopped_reopen_detail,
)
from vexa_meeting_api.bots.spawn.hot_launches import claim_earlier_run, mark_trail, merge_data
from vexa_meeting_api.bots.spawn.planned_claim import claimed_plan_data
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict
from vexa_meeting_api.bots.spawn.sql.seats import (
    account_lock, end_stale_in_room, refuse_busy_sign_in, refuse_lossy_claim, require_free_seat,
)
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT
from vexa_meeting_api.meeting.tables.models import Meeting, new_session
from vexa_meeting_api.bots.spawn.sql.seats import account_turn


class SqlAdmissionQueue:
    """Implements `ports.admission_queue.AdmissionQueue`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def create_meeting_queued(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
        max_queued: Optional[int] = None,
        claimed_at: Optional[str] = None,
        preserve_planned_schedule_until: Optional[str] = None,
    ) -> dict:
        """Write a start that is over its account's ceiling as a ``queued`` row
        (``admission_queue.py``), under the per-account lock and with the same dedup as a start: an open bot
        or a queued request for the room is a ``DuplicateMeeting``; a planned row for the room is
        moved to ``queued`` instead of writing a second row. No session, no seat."""
        async with account_turn(user_id) as wait_s, self._session_factory() as db, account_lock(db, user_id, wait_s):
            ended = await end_stale_in_room(db, user_id, platform, native_meeting_id)
            dup = (await db.execute(
                select(Meeting.status).where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_((*SEAT_STATUSES, "queued", "stopping")),
                )
            )).scalars().all()
            if any(status != "stopping" for status in dup):
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}")
            if dup:
                raise RoomStillLeaving(platform, native_meeting_id)
            if max_queued is not None:
                waiting = int((await db.execute(
                    select(func.count()).select_from(Meeting).where(
                        Meeting.user_id == user_id, Meeting.status == "queued"))).scalar() or 0)
                if waiting >= max_queued:
                    raise MaxBotsExceeded(user_id, max_queued)
            planned = (await db.execute(
                select(Meeting).where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_(("idle", "scheduled")),
                ).order_by(Meeting.created_at.desc()).limit(1).with_for_update()
            )).scalars().first()
            if planned is not None:
                kept = dict(planned.data) if isinstance(planned.data, dict) else {}
                await refuse_lossy_claim(db, planned, kept, data)
                kept.pop("stop_requested", None)
                kept.pop(STOP_REQUESTED_AT, None)
                claim_earlier_run(kept)
                planned.status = "queued"
                planned.end_time = None
                planned.bot_container_id = None
                planned.data = claimed_plan_data(
                    kept, dict(data or {}), claimed_at=claimed_at,
                    preserve_schedule_until=preserve_planned_schedule_until)
                flag_modified(planned, "data")
                m = planned
            else:
                m = Meeting(user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                            status="queued", data=dict(data or {}))
                db.add(m)
            try:
                await db.commit()
            except IntegrityError as e:
                await db.rollback()
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}") from e
            await db.refresh(m)
            return {**_row_to_dict(m), "ended_stale": ended}

    async def admit_queued(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        """Move a ``queued`` row to ``requested`` if its account has a free seat, counted under the
        per-account lock as a start is, and the stored sign-in it names free (``AuthSessionBusy``, as
        for a start). ``MaxBotsExceeded`` leaves it queued; a row that is no longer
        queued (stopped, expired) is a ``DuplicateMeeting``, a stopped one ``MeetingStopped``."""
        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)
        async with account_turn(user_id) as wait_s, self._session_factory() as db, account_lock(db, user_id, wait_s):
            m = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, Meeting.user_id == user_id).with_for_update()
            )).scalars().first()
            data = dict(m.data) if m is not None and isinstance(m.data, dict) else {}
            if m is None or m.status != "queued":
                raise DuplicateMeeting("This request is no longer queued")
            if data.get("stop_requested"):
                raise MeetingStopped(stopped_reopen_detail(meeting_id))
            await require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=meeting_id)
            merged = merge_data(data, data_patch)
            await refuse_busy_sign_in(db, merged, exclude_meeting_id=meeting_id)
            m.status = "requested"
            m.data = mark_trail(merged)
            flag_modified(m, "data")
            if session_uid:
                db.add(new_session(m.id, session_uid))
            await db.commit()
            await db.refresh(m)
            return {**_row_to_dict(m), "ended_stale": []}

    async def list_queued_heads(self, *, limit: int = 2000) -> list:
        """Each account's oldest queued row, the oldest first: one row per account, so the admit
        sweep reaches every account whatever the length of another's queue."""
        heads = (select(func.min(Meeting.id)).where(Meeting.status == "queued")
                 .group_by(Meeting.user_id).scalar_subquery())
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(Meeting.id.in_(heads), Meeting.status == "queued")
                .order_by(Meeting.id).limit(limit)
            )).scalars().all()
            return [_row_to_dict(m) for m in rows]

    async def list_expired_queued(self, *, before: str, limit: int = 2000) -> list:
        """Queued rows whose ``data.admission_queue.deadline`` is at or before ``before`` (both in
        ``admission_queue.py``'s fixed-width ISO form), in any account and any queue position."""
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.status == "queued",
                    Meeting.data["admission_queue"]["deadline"].astext <= before,
                ).order_by(Meeting.id).limit(limit)
            )).scalars().all()
            return [_row_to_dict(m) for m in rows]

    async def count_queued(self) -> int:
        async with self._session_factory() as db:
            return int((await db.execute(
                select(func.count()).select_from(Meeting).where(Meeting.status == "queued"))).scalar() or 0)

    async def admission_queue_view(self, *, user_id: int, since: datetime) -> dict:
        """The account's queued row ids in admit order, and when its requests left the queue
        admitted since ``since`` (naive UTC is assumed for a naive ``since``)."""
        since_naive = since.astimezone(timezone.utc).replace(tzinfo=None) if since.tzinfo else since
        async with self._session_factory() as db:
            queued = (await db.execute(
                select(Meeting.id).where(Meeting.user_id == user_id, Meeting.status == "queued")
                .order_by(Meeting.id)
            )).scalars().all()
            left = (await db.execute(
                select(Meeting.data["admission_queue"]["admitted_at"].astext).where(
                    Meeting.user_id == user_id,
                    Meeting.updated_at >= since_naive,
                    Meeting.data["admission_queue"].has_key("admitted_at"),
                )
            )).scalars().all()
        return {"queued": list(queued), "admitted_at": [a for a in left if a]}
