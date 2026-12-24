"""Holds and ages over the tables. Mixed into the transcript store."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from vexa_meeting_api.meeting.retention.hold import LegalHoldUnreadable, assert_nothing_held
from vexa_meeting_api.meeting.retention.policy import Policies, shortest
from vexa_meeting_api.outputs.transcripts.ports import (
    ARTIFACT_DELETION_FIELD, DELETE_WHEN_ENDED_FIELD, WAITS_FOR_HOLD, without_erased_fields,
)

#: How long placing a hold waits for deletions under way.
PLACE_WAIT = "10s"


def as_hold(row) -> dict:
    return {"id": row.id, "scope": row.scope, "target": row.target, "reason": row.reason,
            "placed_by": row.placed_by, "placed_as": row.placed_as, "placed_at": _iso(row.placed_at),
            "lifted_by": row.lifted_by, "lifted_at": _iso(row.lifted_at)}


def erased_row(data: Optional[dict]) -> bool:
    """The erase finished, and what is left is what it leaves."""
    data = data or {}
    return (data.get(ARTIFACT_DELETION_FIELD) or {}).get("state") == "completed" and without_erased_fields(data) == data


def _iso(at: Optional[datetime]) -> Optional[str]:
    return at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if at else None


def _covered(scope: str, target: str):
    """The meetings a hold covers now."""
    from vexa_meeting_api.meeting.tables.models import Meeting

    if scope == "workspace":
        return Meeting.data["workspace_id"].astext == target
    return (Meeting.id if scope == "meeting" else Meeting.user_id) == int(target)


class SqlHoldCheck:
    """Whether something may be deleted. Uses the session factory of the class it is mixed into."""

    @asynccontextmanager
    async def deleting(self, user_id: int, meeting_id: Optional[int] = None):
        """Around the deletion of ONE thing outside the database. Raises ``HoldRefusal`` when it is held;
        until the block ends no hold can be placed, so keep the block to that one deletion."""
        async with self._session_factory() as db:
            await assert_nothing_held(db, user_id, meeting_id)
            yield

    async def assert_not_held(self, user_id: int, meeting_id: Optional[int] = None) -> None:
        async with self.deleting(user_id, meeting_id):
            pass


class SqlRetention(SqlHoldCheck):
    """The retention part of the store: the holds, the ages, and what they apply to."""

    async def place_hold(self, scope: str, target: str, *, reason: str, placed_by: int, placed_as: str) -> dict:
        """Place a hold and commit it. Waits for deletions under way; one that has not looked yet will see it.
        The answer counts the meetings it covers now, and those deleted, or half deleted, before it."""
        from sqlalchemy import func, select, text
        from sqlalchemy.exc import DBAPIError

        from vexa_meeting_api.meeting.tables.models import LegalHold, Meeting
        from vexa_shared.meeting_tables.legal_hold import HOLD_LOCK

        async with self._session_factory() as db:
            await db.execute(text(f"SET LOCAL lock_timeout = '{PLACE_WAIT}'"))
            try:
                await db.execute(select(func.pg_advisory_xact_lock(HOLD_LOCK)))
            except DBAPIError as e:
                raise LegalHoldUnreadable("The hold was NOT placed: a deletion under way did not end in time; "
                                          "try again") from e
            hold = LegalHold(scope=scope, target=target, reason=reason, placed_by=placed_by, placed_as=placed_as)
            db.add(hold)
            await db.flush()
            await db.refresh(hold)
            covered, gone = (await db.execute(
                select(func.count(), func.count().filter(Meeting.data.has_key(ARTIFACT_DELETION_FIELD)))
                .select_from(Meeting).where(_covered(scope, target)))).one()
            answer = {**as_hold(hold), "meetings": covered, "meetings_deleted_before": gone}
            await db.commit()
            return answer

    async def lift_hold(self, hold_id: int, *, lifted_by: int) -> bool:
        """False when it was lifted already."""
        from sqlalchemy import func, update

        from vexa_meeting_api.meeting.tables.models import LegalHold

        async with self._session_factory() as db:
            done = await db.execute(
                update(LegalHold).where(LegalHold.id == hold_id, LegalHold.lifted_at.is_(None))
                .values(lifted_by=lifted_by, lifted_at=func.now()))
            await db.commit()
            return bool(done.rowcount)

    async def holds(self, *, hold_id: Optional[int] = None, scope: Optional[str] = None,
                    target: Optional[str] = None) -> list[dict]:
        """Every hold ever placed, the lifted ones too, newest first."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import LegalHold

        asked = [column == value for column, value in (
            (LegalHold.id, hold_id), (LegalHold.scope, scope), (LegalHold.target, target)) if value is not None]
        async with self._session_factory() as db:
            rows = (await db.execute(select(LegalHold).where(*asked).order_by(LegalHold.id.desc()))).scalars()
            return [as_hold(row) for row in rows]

    async def meeting_exists(self, meeting_id: int) -> bool:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            return (await db.execute(select(Meeting.id).where(Meeting.id == meeting_id))).first() is not None

    async def set_age(self, scope: str, target: str, days: Optional[int], *, set_by: int) -> None:
        """Set the age of an account's or a workspace's meetings; None takes it away."""
        from sqlalchemy import delete, func
        from sqlalchemy.dialects.postgresql import insert

        from vexa_meeting_api.meeting.tables.models import RetentionPolicy

        async with self._session_factory() as db:
            if days is None:
                await db.execute(delete(RetentionPolicy).where(
                    RetentionPolicy.scope == scope, RetentionPolicy.target == target))
            else:
                values = {"days": days, "set_by": set_by, "updated_at": func.now()}
                await db.execute(insert(RetentionPolicy).values(scope=scope, target=target, **values)
                                 .on_conflict_do_update(index_elements=["scope", "target"], set_=values))
            await db.commit()

    async def ages(self) -> Policies:
        """Every age that is set for an account or a workspace."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import RetentionPolicy

        async with self._session_factory() as db:
            rows = await db.execute(select(RetentionPolicy.scope, RetentionPolicy.target, RetentionPolicy.days))
            return {(scope, target): days for scope, target, days in rows}

    async def maybe_past(self, now: datetime, ages: Policies, default: Optional[int], *,
                         after_id: int, limit: int) -> list[dict]:
        """Finished meetings, not erased yet, that some age may apply to and that are older than the least one,
        by id: ``{id, user_id, workspace_id, ended, held}``. ``ended`` is the end, or the start where no end was
        written; a meeting with neither is not listed."""
        from sqlalchemy import false, func, or_, select, true

        from vexa_meeting_api.meeting.tables.models import Meeting

        least = shortest(ages, default)
        if least is None:
            return []
        ended = func.coalesce(Meeting.end_time, Meeting.start_time)
        workspace = Meeting.data["workspace_id"].astext
        cutoff = now.astimezone(timezone.utc).replace(tzinfo=None) - timedelta(days=least)
        aged = or_(true() if default is not None else false(),
                   Meeting.user_id.in_([int(target) for scope, target in ages if scope == "account"]),
                   workspace.in_([target for scope, target in ages if scope == "workspace"]))
        state = Meeting.data[ARTIFACT_DELETION_FIELD]["state"].astext
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.user_id, workspace.label("workspace_id"), ended.label("ended"),
                       func.meeting_held(Meeting.id, Meeting.user_id, workspace).label("held"))
                .where(Meeting.id > after_id, Meeting.status.in_(("completed", "failed")), ended < cutoff, aged,
                       state.is_distinct_from("completed"))
                .order_by(Meeting.id).limit(limit))).all()
        return [{**row._mapping, "ended": row.ended.replace(tzinfo=timezone.utc)} for row in rows]

    async def is_erased(self, meeting_id: int) -> bool:
        """Read back: the row says its artifacts are deleted, and holds nothing an erase removes."""
        from sqlalchemy import exists, select

        from vexa_meeting_api.meeting.tables.models import Meeting, Transcription

        async with self._session_factory() as db:
            row = (await db.execute(
                select(Meeting.data, exists().where(Transcription.meeting_id == meeting_id))
                .where(Meeting.id == meeting_id))).first()
        if row is None:
            return True
        data, words = row
        return not words and erased_row(data)

    async def wait_for_hold(self, user_id: int, meeting_id: int) -> None:
        """Mark a deletion asked for during the meeting: it is finished when the hold is lifted."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.sharing.sql import owned_by
        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, owned_by(Meeting, user_id)).with_for_update()
            )).scalars().first()
            if meeting is None:
                return
            data = dict(meeting.data or {})
            data[DELETE_WHEN_ENDED_FIELD] = {**(data.get(DELETE_WHEN_ENDED_FIELD) or {}), WAITS_FOR_HOLD: True}
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()

    async def waiting_for_hold(self) -> list[dict]:
        """The deletions ``wait_for_hold`` marked that nothing holds any more: ``{id, user_id}``."""
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting

        state = Meeting.data[ARTIFACT_DELETION_FIELD]["state"].astext
        async with self._session_factory() as db:
            rows = await db.execute(
                select(Meeting.id, Meeting.user_id).where(
                    Meeting.status.in_(("completed", "failed")),
                    Meeting.data.contains({DELETE_WHEN_ENDED_FIELD: {WAITS_FOR_HOLD: True}}),
                    state.is_distinct_from("completed"),
                    ~func.meeting_held(Meeting.id, Meeting.user_id, Meeting.data["workspace_id"].astext))
                .order_by(Meeting.id))
            return [dict(row._mapping) for row in rows]
