"""Seats, the Postgres side. The account lock is a Postgres advisory lock; a unique partial index backs the dedup."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import bindparam, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm.attributes import flag_modified

from vexa_meeting_api.bots.spawn.errors import (
    AuthSessionBusy, DuplicateMeeting, MaxBotsExceeded, MeetingStopped, RoomStillLeaving, StartsBusy,
    stopped_reopen_detail,
)
from vexa_meeting_api.bots.spawn.hot_launches import (
    archive_completion, archive_hot_launch, claim_earlier_run, mark_trail, merge_data, newest_used,
)
from vexa_meeting_api.bots.spawn.planned_claim import claimed_plan_data
from vexa_meeting_api.bots.spawn.ports.meeting_rows import ENDED_BY_START, WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict, _write_failed
from vexa_meeting_api.bots.spawn.sql.signed_in_profile import holds_sign_in
from vexa_meeting_api.bots.spawn.stop_timing import STOP_REQUESTED_AT
from vexa_meeting_api.meeting.retention.hold import assert_not_held, plan_loses
from vexa_meeting_api.meeting.tables.stale_requested import stale_requested
from vexa_meeting_api.meeting.tables.models import Meeting, new_session

#: How long a start waits for other starts of its account, in this process and in the database together,
#: before it answers 503.
ACCOUNT_WAIT_S = 10.0

#: This process's starts of each account, one at a time: the lock, and how many hold it or wait for it.
_turns: dict[int, tuple[asyncio.Lock, int]] = {}


@asynccontextmanager
async def account_turn(user_id):
    """This process's starts of one account, one at a time, before any of them takes a database connection.
    Only the one whose turn it is waits on ``account_lock`` holding a connection, so a burst of one account's
    starts holds one connection of this process's pool, not one each. Yields the seconds left of
    ``ACCOUNT_WAIT_S``, which ``account_lock`` waits at most; raises ``StartsBusy`` when none are left."""
    deadline = asyncio.get_running_loop().time() + ACCOUNT_WAIT_S
    lock, users = _turns.get(user_id) or (asyncio.Lock(), 0)
    _turns[user_id] = (lock, users + 1)
    try:
        try:
            await asyncio.wait_for(lock.acquire(), ACCOUNT_WAIT_S)
        except asyncio.TimeoutError as e:
            raise StartsBusy("Another start of this account is still being counted; retry shortly") from e
        try:
            yield deadline - asyncio.get_running_loop().time()
        finally:
            lock.release()
    finally:
        lock, users = _turns[user_id]
        if users > 1:
            _turns[user_id] = (lock, users - 1)
        else:
            del _turns[user_id]


async def count_seats(db, user_id, exclude_meeting_id=None) -> int:
    stmt = select(func.count()).select_from(Meeting).where(
        Meeting.user_id == user_id,
        Meeting.status.in_(SEAT_STATUSES),
        ~stale_requested(),
        Meeting.platform != "browser_session",  # infra excluded (parent meetings.py:1091)
    )
    if exclude_meeting_id is not None:
        stmt = stmt.where(Meeting.id != exclude_meeting_id)
    return int((await db.execute(stmt)).scalar() or 0)


@asynccontextmanager
async def account_lock(db, user_id, wait_s):
    """The caller's transaction under the per-user advisory lock (freed at its end). It waits at most
    ``wait_s`` (at least a millisecond) for this or any later lock, then raises ``StartsBusy``."""
    try:
        await db.execute(text(f"SET LOCAL lock_timeout = '{max(1, int(wait_s * 1000))}ms'"))
        # asyncpg needs a bound int param (not a literal-format string), so bind it explicitly.
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id)))
        yield
    except DBAPIError as e:
        if getattr(e.orig, "sqlstate", None) != "55P03":      # lock_not_available
            raise
        await db.rollback()
        raise StartsBusy("Another start of this account is still being counted; retry shortly") from e


async def require_free_seat(db, user_id, max_concurrent, *, exclude_meeting_id=None) -> None:
    """The account's cap, counted in the caller's transaction, which holds the per-user lock. A cap
    <= 0 is depleted; ``None`` is no cap."""
    if max_concurrent is None:
        return
    if max_concurrent <= 0 or await count_seats(db, user_id, exclude_meeting_id) >= max_concurrent:
        raise MaxBotsExceeded(user_id, max_concurrent)


async def end_stale_in_room(db, user_id, platform, native_meeting_id) -> list:
    """End the account's ``stale_requested`` rows for this room, in the caller's transaction, which holds
    the account lock, and answer them. Flushed, so that the room is free for the row the caller writes
    next."""
    held = (await db.execute(
        select(Meeting.id).where(
            Meeting.user_id == user_id,
            Meeting.platform == platform,
            Meeting.platform_specific_id == native_meeting_id,
            stale_requested(),
        ).order_by(Meeting.id).with_for_update()
    )).scalars().all()
    if not held:
        return []
    # Asked again now that they are locked: one may have got a session while we waited.
    rows = (await db.execute(
        select(Meeting).where(Meeting.id.in_(held), stale_requested()).order_by(Meeting.id)
    )).scalars().all()
    for m in rows:
        workload = m.bot_container_id or None
        _write_failed(
            m, reason=ENDED_BY_START, failure_stage="requested", completion_reason="stopped",
            data={"stop_requested": True, STOP_REQUESTED_AT: datetime.now(timezone.utc).isoformat(),
                  **({WORKLOAD_LEFT: workload} if workload else {})},
        )
    await db.flush()
    for m in rows:
        await db.refresh(m)      # updated_at is the database's
    return [_row_to_dict(m) for m in rows]


#: The first key of the two-key advisory locks on a stored sign-in, apart from the one-key account locks.
SIGN_IN_LOCK = 1


async def refuse_busy_sign_in(db, data, *, exclude_meeting_id=None) -> None:
    """The deployment's one stored sign-in runs one bot at a time. Starts of different accounts that name
    it wait for each other here, in the caller's transaction, and ``AuthSessionBusy`` names the meeting
    already using it. A bot account's sign-in may be in any number of meetings."""
    path = (data or {}).get("auth_userdata_path")
    if not path or (data or {}).get("bot_account_id") is not None:
        return
    await db.execute(text("SELECT pg_advisory_xact_lock(:space, hashtext(:path))").bindparams(
        bindparam("space", SIGN_IN_LOCK), bindparam("path", path)))
    stmt = select(Meeting.id).where(holds_sign_in(), Meeting.data["auth_userdata_path"].astext == path)
    if exclude_meeting_id is not None:
        stmt = stmt.where(Meeting.id != exclude_meeting_id)
    busy = (await db.execute(stmt.limit(1))).scalars().first()
    if busy is not None:
        raise AuthSessionBusy(busy, path)


def _taken(platform, native_meeting_id) -> str:
    return f"An active meeting already exists for {platform}/{native_meeting_id}"


async def _refuse_taken_room(db, user_id, platform, native_meeting_id) -> None:
    """``DuplicateMeeting`` when the account has an open row for the room, read under its lock;
    ``RoomStillLeaving`` when that row's bot is leaving, which the unique index counts as open too."""
    dup = (
        await db.execute(
            select(Meeting.status).where(
                Meeting.user_id == user_id,
                Meeting.platform == platform,
                Meeting.platform_specific_id == native_meeting_id,
                Meeting.status.in_((*SEAT_STATUSES, "stopping")),
            )
        )
    ).scalars().all()
    if any(status in SEAT_STATUSES for status in dup):
        raise DuplicateMeeting(_taken(platform, native_meeting_id))
    if dup:
        raise RoomStillLeaving(platform, native_meeting_id)


async def refuse_lossy_claim(db, plan, planned: dict, data) -> None:
    """``HoldRefusal`` when this start would take a held plan out of its workspace or write over what it says of its
    subject and its people, as an edit of the plan is refused. The caller holds the row's lock."""
    if plan_loses(planned, dict(data or {})):
        await assert_not_held(db, plan)


async def _claim_planned_row(db, user_id, platform, native_meeting_id, data, *, claimed_at,
                             preserve_schedule_until) -> Optional[Meeting]:
    """The account's planned row for the room (`idle`/`scheduled`), made this start's row, or None.

    Without it the unique partial index, which covers the planned statuses too, would refuse the
    start. Spawn keys merge OVER the planned data; the plan's `title`, `scheduled_at`, `auto_join` and
    `calendar_uid` survive, and its `workspace_id` unless the start names another, so that the plan, its
    workspace and the transcript live on ONE row. A later calendar occurrence's `scheduled_at` does not: planned_claim.py."""
    claimable = (await db.execute(
        select(Meeting).where(
            Meeting.user_id == user_id,
            Meeting.platform == platform,
            Meeting.platform_specific_id == native_meeting_id,
            Meeting.status.in_(("idle", "scheduled")),
        ).order_by(Meeting.created_at.desc()).limit(1).with_for_update()
    )).scalars().first()
    if claimable is None:
        return None
    planned = dict(claimable.data) if isinstance(claimable.data, dict) else {}
    await refuse_lossy_claim(db, claimable, planned, data)
    # This start supersedes an earlier stop of the plan. A stop ends a planned row, so only a row an
    # older version wrote still has the mark; left on, it would stop the bot just asked for.
    planned.pop("stop_requested", None)
    planned.pop(STOP_REQUESTED_AT, None)
    claim_earlier_run(planned)
    claimable.status = "requested"
    claimable.end_time = None
    claimable.bot_container_id = None
    claimable.data = mark_trail(claimed_plan_data(
        planned, {**dict(data or {}), **newest_used(planned, data)},
        claimed_at=claimed_at, preserve_schedule_until=preserve_schedule_until))
    flag_modified(claimable, "data")
    return claimable


def _refuse_stopped_or_deleting(m, data) -> None:
    """The last check before a row is started again, whoever asks. The caller holds the row's lock, so a
    stop or a deletion committing at the same time is either seen here or finds the row moved."""
    from vexa_meeting_api.outputs.transcripts.ports import takes_no_more_words   # transcripts imports this package

    if data.get("stop_requested"):
        raise MeetingStopped(stopped_reopen_detail(m.id))
    closed = takes_no_more_words(data) or any(
        r.get("deletion_pending") for r in (data.get("recordings") or [])
        if isinstance(r, dict)
    )
    if m.status not in ("completed", "failed") or closed:
        raise DuplicateMeeting("Terminal meeting is no longer reusable")


async def _commit_with_session(db, m, session_uid, *, taken: str) -> None:
    """Commit the row and its run's session together. ``IntegrityError`` is the unique partial index: an
    open row for the room was written past this account's lock; ``DuplicateMeeting`` says ``taken``."""
    try:
        if session_uid:
            await db.flush()
            db.add(new_session(m.id, session_uid))
        await db.commit()
    except IntegrityError as e:
        await db.rollback()
        raise DuplicateMeeting(taken) from e
    await db.refresh(m)


class SqlSeats:
    """Implements `ports.seats.Seats`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def create_meeting_guarded(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        data: dict,
        max_concurrent: Optional[int] = None,
        exclude_meeting_id: Optional[int] = None,
        session_uid: Optional[str] = None,
        claimed_at: Optional[str] = None,
        preserve_planned_schedule_until: Optional[str] = None,
    ) -> dict:
        """ATOMIC dedup + cap + insert in ONE transaction (ROB1/ROB2).

        With ``session_uid`` the run's ``MeetingSession`` is written in the same transaction.

        The TOCTOU-safe spawn primitive. Two layers guard it:

          * a per-user ``pg_advisory_xact_lock(:user_id)`` taken as the FIRST statement so concurrent
            spawns for the SAME user SERIALIZE through this txn (the lock auto-releases at commit/
            rollback). With the lock held, the dedup query + cap COUNT + INSERT see a stable snapshot.
          * a unique partial index on active rows (``uq_meeting_active_user_platform_native`` — see
            meeting/tables/models.py) as the DB-level backstop: if a racing transaction (or a different
            meeting-api process not covered by THIS advisory lock) inserted a duplicate active row, the
            INSERT's commit raises ``IntegrityError`` → mapped to ``DuplicateMeeting``.
        """
        # 0. depleted — a cap <= 0 means NO bots allowed (0 is "depleted", never "unlimited");
        #    reject before touching the DB. Only ``None`` (no cap provided) skips the gate.
        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)

        # Per-user serialization: hold the advisory lock for the whole transaction.
        async with account_turn(user_id) as wait_s, self._session_factory() as db, account_lock(db, user_id, wait_s):
            # A stale `requested` row has no bot, and this start ends it; any other open row takes the room.
            ended = await end_stale_in_room(db, user_id, platform, native_meeting_id)
            await _refuse_taken_room(db, user_id, platform, native_meeting_id)
            await require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=exclude_meeting_id)
            await refuse_busy_sign_in(db, data, exclude_meeting_id=exclude_meeting_id)
            m = await _claim_planned_row(db, user_id, platform, native_meeting_id, data, claimed_at=claimed_at,
                                         preserve_schedule_until=preserve_planned_schedule_until)
            if m is None:
                m = Meeting(
                    user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                    status="requested", data=dict(data or {}),
                )
                db.add(m)
            # Still the transaction the checks ran in, so check and write are one step.
            await _commit_with_session(db, m, session_uid, taken=_taken(platform, native_meeting_id))
            return {**_row_to_dict(m), "ended_stale": ended}

    async def reopen_meeting(
        self,
        *,
        meeting_id: int,
        user_id: int,
        max_concurrent: Optional[int] = None,
        data_patch: Optional[dict] = None,
        session_uid: Optional[str] = None,
    ) -> dict:
        # The per-user lock create_meeting_guarded takes, before the row lock: a continued run is a
        # start, and starts of one account are counted one at a time.
        async with account_turn(user_id) as wait_s, self._session_factory() as db, account_lock(db, user_id, wait_s):
            await require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=meeting_id)
            m = (
                await db.execute(
                    select(Meeting).where(Meeting.id == meeting_id).with_for_update()
                )
            ).scalars().first()
            if m is None:
                raise DuplicateMeeting("The meeting to continue no longer exists")
            data = dict(m.data) if isinstance(m.data, dict) else {}
            _refuse_stopped_or_deleting(m, data)
            await refuse_busy_sign_in(db, data_patch, exclude_meeting_id=meeting_id)
            ended = await end_stale_in_room(db, user_id, m.platform, m.platform_specific_id)
            archive_hot_launch(data, m.status)
            m.status = "requested"
            m.end_time = None
            m.bot_container_id = None
            archive_completion(data)
            m.data = mark_trail(merge_data(data, data_patch))
            flag_modified(m, "data")
            # updated_at is set server-side by the column's onupdate=func.now() (main's pattern);
            # never write a tz-aware Python datetime into the naive column (asyncpg DataError).
            # What takes the room here is a plan, or a start in between.
            await _commit_with_session(
                db, m, session_uid,
                taken="Another meeting of yours is open for this room; use that one or end it first")
            return {**_row_to_dict(m), "ended_stale": ended}

    async def count_active_bots(self, *, user_id: int, exclude_meeting_id: Optional[int] = None) -> int:
        async with self._session_factory() as db:
            return await count_seats(db, user_id, exclude_meeting_id)
