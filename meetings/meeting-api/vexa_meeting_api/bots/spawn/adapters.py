"""Production adapters — the real ``MeetingRepo`` (SQLAlchemy) + ``RuntimeClient`` (runtime.v1 HTTP).

Thin translations of the ports to the concrete clients, exactly as the parent's
``meetings.request_bot`` did (SQLAlchemy INSERTs for the meeting + session; an httpx POST to the
runtime kernel's ``POST /workloads``). They carry NO test logic.

Heavy imports (SQLAlchemy, httpx) are LAZY (inside the methods / ``build_production_router``) so the
package can be imported and unit-tested with the in-memory fakes without those runtime deps in the
gate venv — which is why ``pyproject.toml`` needs no ``greenlet`` pin.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.doors.outbound import runtime_fault
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.bots.lifecycle.machine import dominant_completion_reason
from vexa_meeting_api.meeting.tables import new_session, stale_requested
from vexa_meeting_api.bots.spawn.debt import book_debt_entry, settle_debt_entry
from vexa_meeting_api.bots.spawn.planned_claim import claimed_plan_data
from vexa_meeting_api.bots.spawn.ports import (
    DuplicateMeeting,
    MaxBotsExceeded,
    MeetingStopped,
    QuotaExceeded,
    SpawnFailed,
    StartsBusy,
    WorkloadUnknown,
    BOT_WROTE_AT,
    ENDED_BY_START,
    STOP_REQUESTED_AT,
    WORKLOAD_LEFT,
    _archive_completion,
    both_heard,
    _archive_hot_launch,
    _claim_earlier_run,
    _mark_trail,
    HOT_LAUNCHES_WINDOW,
    hot_launches,
    merge_data,
    newest_used,
    _stopped_reopen_detail,
    quiet_since,
    reconcile_grace_for_status,
)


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


def _respawn_retired(data, workload_id) -> bool:
    from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import retired_workload

    return retired_workload(data if isinstance(data, dict) else {}, workload_id)


#: The statuses in which a bot holds one of its account's seats. ``needs_help`` is one: that bot's
#: workload is running and waits for a person.
_SEAT_STATUSES = ("requested", "joining", "awaiting_admission", "needs_help", "active")


async def _count_seats(db, user_id, exclude_meeting_id=None) -> int:
    from sqlalchemy import func, select

    from vexa_meeting_api.meeting.tables.models import Meeting

    stmt = select(func.count()).select_from(Meeting).where(
        Meeting.user_id == user_id,
        Meeting.status.in_(_SEAT_STATUSES),
        ~stale_requested(),
        Meeting.platform != "browser_session",  # infra excluded (parent meetings.py:1091)
    )
    if exclude_meeting_id is not None:
        stmt = stmt.where(Meeting.id != exclude_meeting_id)
    return int((await db.execute(stmt)).scalar() or 0)


def _holds_sign_in():
    """The SQL condition on ``Meeting`` for a row whose bot may still use the stored sign-in it names."""
    from sqlalchemy import or_

    from vexa_meeting_api.meeting.tables.models import Meeting

    return or_(Meeting.status.in_(("requested", "joining", "awaiting_admission", "active", "stopping")),
               Meeting.data.has_key(WORKLOAD_LEFT))


#: How long a start waits for another start of its account before it answers 503.
_ACCOUNT_LOCK_WAIT = "10s"


@asynccontextmanager
async def _account_lock(db, user_id):
    """The caller's transaction under the per-user advisory lock (freed at its end). It waits at most
    ``_ACCOUNT_LOCK_WAIT`` for this or any later lock, then raises ``StartsBusy``."""
    from sqlalchemy import bindparam, text
    from sqlalchemy.exc import DBAPIError

    try:
        await db.execute(text(f"SET LOCAL lock_timeout = '{_ACCOUNT_LOCK_WAIT}'"))
        # asyncpg needs a bound int param (not a literal-format string), so bind it explicitly.
        await db.execute(
            text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id)))
        yield
    except DBAPIError as e:
        if getattr(e.orig, "sqlstate", None) != "55P03":      # lock_not_available
            raise
        await db.rollback()
        raise StartsBusy("Another start of this account is still being counted; retry shortly") from e


async def _require_free_seat(db, user_id, max_concurrent, *, exclude_meeting_id=None) -> None:
    """The account's cap, counted in the caller's transaction, which holds the per-user lock. A cap
    <= 0 is depleted; ``None`` is no cap."""
    if max_concurrent is None:
        return
    if max_concurrent <= 0 or await _count_seats(db, user_id, exclude_meeting_id) >= max_concurrent:
        raise MaxBotsExceeded(user_id, max_concurrent)


def _write_failed(m, *, reason, failure_stage, completion_reason, data) -> None:
    """The terminal ``failed`` of a row the caller holds locked (``fail_meeting``)."""
    from sqlalchemy.orm.attributes import flag_modified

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


async def _end_stale_in_room(db, user_id, platform, native_meeting_id) -> list:
    """End the account's ``stale_requested`` rows for this room, in the caller's transaction, which holds
    the account lock, and answer them. Flushed, so that the room is free for the row the caller writes
    next."""
    from sqlalchemy import select

    from vexa_meeting_api.meeting.tables.models import Meeting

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


class SqlAlchemyMeetingRepo:
    """``MeetingRepo`` over a SQLAlchemy-async ``session_factory`` (``meetings`` /
    ``meeting_sessions`` tables). Carve of the parent ``meetings.request_bot`` DB ops."""

    def __init__(self, session_factory):
        self._session_factory = session_factory

    async def find_active(self, user_id, platform, native_meeting_id) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_(_SEAT_STATUSES),
                )
                .order_by(Meeting.created_at.desc())
            )
            m = (await db.execute(stmt)).scalars().first()
            return _row_to_dict(m) if m else None

    async def find_active_rows(self, user_id, platform, native_meeting_id) -> list:
        """Every non-terminal row for (user, platform, native), newest first — the user-stop's
        eviction set. ``stopping`` is included: it is still non-terminal, and the caller
        de-duplicates on ``data.stop_requested``, not on status."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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

    async def recent_transcript_languages(self, user_id, meetings: int = 10) -> dict:
        """``{language: segment count}`` over this person's last ``meetings`` completed meetings —
        the history tier of transcription-language.v1."""
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting, Transcription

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

    async def find_active_rows_bound(self, platform, native_meeting_id, workspace_ids) -> list:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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

    async def find_active_by_userdata(self, userdata_s3_path) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    _holds_sign_in(),
                    Meeting.data["auth_userdata_path"].astext == userdata_s3_path,
                )
                .order_by(Meeting.created_at.desc())
            )
            m = (await db.execute(stmt)).scalars().first()
            return _row_to_dict(m) if m else None

    async def count_active_by_userdata(self, userdata_s3_path, exclude_meeting_id=None) -> int:
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(func.count())
                .select_from(Meeting)
                .where(
                    _holds_sign_in(),
                    Meeting.data["auth_userdata_path"].astext == userdata_s3_path,
                )
            )
            if exclude_meeting_id is not None:
                stmt = stmt.where(Meeting.id != exclude_meeting_id)
            return int((await db.execute(stmt)).scalar() or 0)

    async def bot_hot_launches(self, fingerprint, *, content=None, limit, since=None, until=None) -> list:
        from datetime import datetime, timezone

        from sqlalchemy import BigInteger, cast, or_, select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

        oldest = datetime.now(timezone.utc).replace(tzinfo=None) - HOT_LAUNCHES_WINDOW
        since = max(since, oldest) if since is not None else oldest
        epoch = lambda t: int(t.replace(tzinfo=timezone.utc).timestamp())
        # Each launch has a session, so the sessions say which meetings were launched lately, whenever they were created. Read
        # first: the index on data finds every launch there ever was, and checking one takes reading its data.
        recent = (select(MeetingSession.meeting_id).distinct()
                  .where(MeetingSession.session_start_time >= since.replace(tzinfo=timezone.utc))
                  .cte("recent").prefix_with("MATERIALIZED"))
        data = Meeting.data
        keys = ("bot_hot", "bot_hot_ran", "bot_hot_before", "status_transition", "stop_requested", "completion_reason")
        launched = cast(data["bot_hot"]["launched"].as_string(), BigInteger)
        # by its fingerprint, or by its content under any name
        of_it = [{"bot_hot": {"fingerprint": fingerprint}}, *([{"bot_hot": {"content": content}}] if content else [])]
        stmt = (
            select(Meeting.user_id, Meeting.platform, Meeting.platform_specific_id.label("native_meeting_id"), Meeting.status,
                   *(data[k].label(k) for k in keys))
            .join(recent, recent.c.meeting_id == Meeting.id)
            .where(or_(*(data.contains(one) for one in of_it),
                       *(data.contains({"bot_hot_before": [one]}) for one in of_it)))
            .order_by(launched.desc().nulls_last()).limit(limit)
        )
        if until is not None:
            stmt = stmt.where(or_(launched <= epoch(until), data.has_key("bot_hot_before")))
        async with self._session_factory() as db:
            rows = [{"user_id": r["user_id"], "platform": r["platform"], "native_meeting_id": r["native_meeting_id"],
                     "status": r["status"], "data": {k: r[k] for k in keys}}
                    for r in (await db.execute(stmt)).mappings()]
        return hot_launches(rows, fingerprint, content=content, limit=limit, since=since, until=until)

    async def latest_bot_hot_rollout(self) -> Optional[tuple]:
        from sqlalchemy import BigInteger, cast, select

        from vexa_meeting_api.meeting.tables.models import Meeting

        # Meeting rows are the only place this is remembered: a cleanup or retention of them must keep the newest row with
        # bot_hot_used, or first move what it holds to a row of its own (bots/hot/README.md).
        # Read once, as a process takes its first rollout, through ix_meeting_data_gin. Few rows have the key: a process writes it
        # to five accounts' rows per rollout and to one an hour after that (HotBots.to_remember).
        newest_used = Meeting.data["bot_hot_used"]
        rev = cast(newest_used["rev"].as_string(), BigInteger)          # a revision goes up to 2**53 - 1
        sha256 = newest_used["sha256"].as_string()
        async with self._session_factory() as db:
            found = (await db.execute(select(rev, sha256).where(Meeting.data.has_key("bot_hot_used"))
                                      .order_by(rev.desc(), sha256.is_(None)).limit(1))).first()
            return tuple(found) if found is not None else None

    async def latest_auth_session(self, userdata_s3_path) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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

    async def room_history(self, platform, native_meeting_id, since) -> list:
        """Every person's meetings of one room created at or after ``since``, newest first, at most
        room_memory.HISTORY_LIMIT (bot_spawn/room_memory.py reads only their join outcomes)."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting
        from vexa_meeting_api.bots.spawn.room_memory import HISTORY_LIMIT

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

    async def find_latest(self, user_id, platform, native_meeting_id) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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

    async def get_meeting(self, meeting_id) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            m = (
                await db.execute(select(Meeting).where(Meeting.id == meeting_id))
            ).scalars().first()
            return _row_to_dict(m) if m else None

    async def reopen_meeting(self, *, meeting_id, user_id, max_concurrent=None, data_patch=None,
                             session_uid=None) -> dict:
        from sqlalchemy import select
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        # The per-user lock create_meeting_guarded takes, before the row lock: a continued run is a
        # start, and starts of one account are counted one at a time.
        async with self._session_factory() as db, _account_lock(db, user_id):
            await _require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=meeting_id)
            m = (
                await db.execute(
                    select(Meeting).where(Meeting.id == meeting_id).with_for_update()
                )
            ).scalars().first()
            data = dict(m.data) if isinstance(m.data, dict) else {}
            # Last line of defense behind the service-level 409: a row the USER stopped is never
            # reopened in place, by any caller. Under the row lock, so a stop committing concurrently
            # is either visible here or lands on a row this txn has already moved.
            if data.get("stop_requested"):
                raise MeetingStopped(_stopped_reopen_detail(meeting_id))
            # The same last line of defense for deletion: a row whose artifacts are erased, or being
            # erased, is not reusable. Under the same lock, so a deletion committing concurrently is
            # either visible here or lands on a row this txn has already moved.
            deletion_pending = data.get("artifact_deletion") or any(
                r.get("deletion_pending") for r in (data.get("recordings") or [])
                if isinstance(r, dict)
            )
            if m.status not in ("completed", "failed") or deletion_pending:
                raise DuplicateMeeting("Terminal meeting is no longer reusable")
            ended = await _end_stale_in_room(db, user_id, m.platform, m.platform_specific_id)
            _archive_hot_launch(data, m.status)
            m.status = "requested"
            m.end_time = None
            m.bot_container_id = None
            _archive_completion(data)
            m.data = _mark_trail(merge_data(data, data_patch))
            flag_modified(m, "data")
            if session_uid:
                db.add(new_session(m.id, session_uid))
            # updated_at is set server-side by the column's onupdate=func.now() (main's pattern);
            # never write a tz-aware Python datetime into the naive column (asyncpg DataError).
            try:
                await db.commit()
            except IntegrityError as e:
                # The account has another open row for this room (a plan, or a start in between).
                await db.rollback()
                raise DuplicateMeeting(
                    "Another meeting of yours is open for this room; use that one or end it first") from e
            await db.refresh(m)
            return {**_row_to_dict(m), "ended_stale": ended}

    async def create_meeting_queued(self, *, user_id, platform, native_meeting_id, data,
                                    max_queued=None, claimed_at=None,
                                    preserve_planned_schedule_until=None) -> dict:
        """Write a start that is over its account's ceiling as a ``queued`` row (bot_spawn.
        admission_queue), under the per-account lock and with the same dedup as a start: an open bot
        or a queued request for the room is a ``DuplicateMeeting``; a planned row for the room is
        moved to ``queued`` instead of writing a second row. No session, no seat."""
        from sqlalchemy import select
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db, _account_lock(db, user_id):
            ended = await _end_stale_in_room(db, user_id, platform, native_meeting_id)
            dup = (await db.execute(
                select(Meeting.id).where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_((*_SEAT_STATUSES, "queued")),
                )
            )).scalars().first()
            if dup is not None:
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}")
            if max_queued is not None:
                from sqlalchemy import func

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
                kept.pop("stop_requested", None)
                kept.pop(STOP_REQUESTED_AT, None)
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

    async def admit_queued(self, *, meeting_id, user_id, max_concurrent=None, data_patch=None,
                           session_uid=None) -> dict:
        """Move a ``queued`` row to ``requested`` if its account has a free seat, counted under the
        per-account lock as a start is. ``MaxBotsExceeded`` leaves it queued; a row that is no longer
        queued (stopped, expired) is a ``DuplicateMeeting``, a stopped one ``MeetingStopped``."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)
        async with self._session_factory() as db, _account_lock(db, user_id):
            m = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, Meeting.user_id == user_id).with_for_update()
            )).scalars().first()
            data = dict(m.data) if m is not None and isinstance(m.data, dict) else {}
            if m is None or m.status != "queued":
                raise DuplicateMeeting("This request is no longer queued")
            if data.get("stop_requested"):
                raise MeetingStopped(_stopped_reopen_detail(meeting_id))
            await _require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=meeting_id)
            m.status = "requested"
            m.data = _mark_trail(merge_data(data, data_patch))
            flag_modified(m, "data")
            if session_uid:
                db.add(new_session(m.id, session_uid))
            await db.commit()
            await db.refresh(m)
            return {**_row_to_dict(m), "ended_stale": []}

    async def list_queued_heads(self, *, limit: int = 2000) -> list:
        """Each account's oldest queued row, the oldest first: one row per account, so the admit
        sweep reaches every account whatever the length of another's queue."""
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting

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
        bot_spawn.admission_queue's fixed-width ISO form), in any account and any queue position."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.status == "queued",
                    Meeting.data["admission_queue"]["deadline"].astext <= before,
                ).order_by(Meeting.id).limit(limit)
            )).scalars().all()
            return [_row_to_dict(m) for m in rows]

    async def count_queued(self) -> int:
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            return int((await db.execute(
                select(func.count()).select_from(Meeting).where(Meeting.status == "queued"))).scalar() or 0)

    async def admission_queue_view(self, *, user_id, since) -> dict:
        """The account's queued row ids in admit order, and when its requests left the queue
        admitted since ``since`` (naive UTC is assumed for a naive ``since``)."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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

    async def get_status_by_session(self, *, session_uid) -> Optional[str]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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

    async def get_lifecycle_state_by_session(self, *, session_uid) -> Optional[dict]:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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

    async def is_newest_session(self, *, session_uid) -> Optional[bool]:
        from sqlalchemy import func, select

        from vexa_meeting_api.meeting.tables.models import MeetingSession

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

    async def find_by_container(self, *, bot_container_id) -> Optional[dict]:
        """The meeting + latest session for a workload id — used by the runtime callback (CC5) to drive a
        synthetic ``failed`` for a workload that died before the bot reported. ``{meeting_id, status,
        session_uid, stop_requested}`` or ``None``.

        ``stop_requested`` carries the user's intent so the synthetic terminal can tell a bot the USER
        abandoned from one that timed out on its own — the two earn different completion reasons, and
        only the latter may be retried."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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
                "respawn_retired": _respawn_retired(data, bot_container_id),
            }

    async def update_meeting_status(
        self, *, session_uid, status, completion_reason=None, failure_stage=None, data=None,
        only_from=None,
    ) -> None:
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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
            m.status = status
            merged = dict(m.data) if isinstance(m.data, dict) else {}
            if completion_reason is not None:
                merged["completion_reason"] = completion_reason
            if failure_stage is not None:
                merged["failure_stage"] = failure_stage
            for k, v in (data or {}).items():
                merged[k] = v
            if status in ("completed", "failed"):
                # Delivery marker (#807): `completed` alone means "the bot exited cleanly" — it says
                # nothing about whether a transcript exists. Persisting the segment count at the
                # terminal transition makes completed-but-empty meetings (roughly half of hosted
                # completions) queryable and alertable instead of indistinguishable from successes.
                from sqlalchemy import func as _func

                from vexa_meeting_api.meeting.tables.models import Transcription

                merged["segments_captured"] = (
                    await db.execute(
                        select(_func.count()).select_from(Transcription).where(Transcription.meeting_id == m.id)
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

    async def count_active_bots(self, *, user_id, exclude_meeting_id=None) -> int:
        async with self._session_factory() as db:
            return await _count_seats(db, user_id, exclude_meeting_id)

    async def list_stale_stopping(
        self, *, older_than_seconds: float
    ) -> list[tuple[int, str, Optional[str]]]:
        """Meetings stuck in ``stopping`` longer than ``older_than_seconds`` — with their latest
        session_uid AND ``bot_container_id``. The stop-reconcile backstop completes these (the bot was
        told to leave but never sent its own terminal callback) AND kills the workload (CC6), since an
        ACTIVE bot that missed the fire-and-forget leave is an orphan until torn down. Returns
        ``[(meeting_id, session_uid, bot_container_id), …]`` (bot_container_id may be ``None``)."""
        from datetime import datetime, timezone

        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting.id, Meeting.updated_at, MeetingSession.session_uid,
                           Meeting.bot_container_id, Meeting.data[STOP_REQUESTED_AT].astext,
                           Meeting.data[BOT_WROTE_AT].astext)
                    .join(MeetingSession, MeetingSession.meeting_id == Meeting.id)
                    .where(Meeting.status == "stopping")
                    .order_by(MeetingSession.id.desc())
                )
            ).all()
        now = datetime.now(timezone.utc)
        out: dict[int, tuple[str, Optional[str]]] = {}
        for mid, upd, sid, bcid, stopped_at, wrote_at in rows:
            u = quiet_since("stopping", upd, {STOP_REQUESTED_AT: stopped_at, BOT_WROTE_AT: wrote_at},
                            older_than_seconds)
            if mid in out or u is None or not sid:
                continue
            if (now - u).total_seconds() >= older_than_seconds:
                out[mid] = (sid, bcid)
        return [(mid, sid, bcid) for mid, (sid, bcid) in out.items()]

    async def list_stale_nonterminal(
        self, *, stop_grace: float, active_grace: float, preactive_grace: Optional[float] = None
    ) -> list[tuple[int, str, str, Optional[str], bool]]:
        """Meetings stuck in ANY non-terminal status whose row has gone quiet past its grace window —
        a bot that exited (or vanished) without ever sending its terminal lifecycle callback leaves the
        row hung here forever. ``updated_at`` is bumped on every status change AND on segment/heartbeat
        persistence. NOTE: for a LIVE status (`active`) ``updated_at`` staleness is a
        CANDIDATE signal only — the sweep additionally gates the active-reap on runtime workload
        liveness (see ``reconcile.py``), because a silent-but-live bot stops bumping ``updated_at``.

        Per-row window: ``stopping`` and a stopped `needs_help` use ``stop_grace`` (clear them fast), a
        PRE-ACTIVE row (`requested`/`joining`/`awaiting_admission`/`needs_help` — the bot has not reached the
        meeting yet, and holds the lobby budget the control plane handed it) uses ``preactive_grace``,
        everything else ``active_grace`` (a longer idle so a momentarily-quiet live bot is not
        reaped). Returns ``[(meeting_id, status, session_uid, bot_container_id, stop_requested), …]`` with
        the LATEST session_uid per meeting (mirrors ``list_stale_stopping``)."""
        from datetime import datetime, timezone

        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

        non_terminal = sorted(BOT_RUNNING_STATUSES)
        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting.id, Meeting.status, Meeting.updated_at,
                           MeetingSession.session_uid, Meeting.bot_container_id, Meeting.data)
                    .join(MeetingSession, MeetingSession.meeting_id == Meeting.id)
                    .where(Meeting.status.in_(non_terminal))
                    .order_by(MeetingSession.id.desc())
                )
            ).all()
        now = datetime.now(timezone.utc)
        out: dict[int, tuple[str, str, Optional[str], bool]] = {}
        for mid, status, upd, sid, bcid, data in rows:
            stop_req = bool(isinstance(data, dict) and data.get("stop_requested"))
            grace = reconcile_grace_for_status(status, stop_grace, active_grace, preactive_grace,
                                               stop_requested=stop_req)
            u = quiet_since(status, upd, data, grace)
            if mid in out or u is None or not sid:
                continue
            if (now - u).total_seconds() >= grace:
                out[mid] = (status, sid, bcid, stop_req)
        return [(mid, st, sid, bcid, sr) for mid, (st, sid, bcid, sr) in out.items()]

    async def list_unstarted(self) -> list[tuple[int, Optional[str]]]:
        """``[(meeting_id, bot_container_id)]`` of the ``stale_requested`` rows: the listings above join
        the session, which these do not have."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            return [(mid, bcid or None) for mid, bcid in (await db.execute(
                select(Meeting.id, Meeting.bot_container_id).where(stale_requested()).order_by(Meeting.id)
            )).all()]

    async def list_workloads_left(self) -> list[tuple[int, str]]:
        """``[(meeting_id, workload)]`` a new start left behind with the row it ended (``WORKLOAD_LEFT``)."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            return [(mid, workload) for mid, workload in (await db.execute(
                select(Meeting.id, Meeting.data[WORKLOAD_LEFT].astext)
                .where(Meeting.data.has_key(WORKLOAD_LEFT)).order_by(Meeting.id)
            )).all()]

    async def create_meeting(self, *, user_id, platform, native_meeting_id, data) -> dict:
        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            m = Meeting(
                user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                status="requested", data=dict(data or {}),
            )
            db.add(m)
            await db.commit()
            await db.refresh(m)
            return _row_to_dict(m)

    async def create_meeting_guarded(
        self, *, user_id, platform, native_meeting_id, data, max_concurrent=None,
        exclude_meeting_id=None, session_uid=None,
        claimed_at=None,
        preserve_planned_schedule_until=None,
    ) -> dict:
        """ATOMIC dedup + cap + insert in ONE transaction (ROB1/ROB2).

        With ``session_uid`` the run's ``MeetingSession`` is written in the same transaction.

        The TOCTOU-safe spawn primitive. Two layers guard it:

          * a per-user ``pg_advisory_xact_lock(:user_id)`` taken as the FIRST statement so concurrent
            spawns for the SAME user SERIALIZE through this txn (the lock auto-releases at commit/
            rollback). With the lock held, the dedup query + cap COUNT + INSERT see a stable snapshot.
          * a unique partial index on active rows (``uq_meeting_active_user_platform_native`` — see
            sessions/models.py) as the DB-level backstop: if a racing transaction (or a different
            meeting-api process not covered by THIS advisory lock) inserted a duplicate active row, the
            INSERT's commit raises ``IntegrityError`` → mapped to ``DuplicateMeeting``.
        """
        from sqlalchemy import select
        from sqlalchemy.exc import IntegrityError

        from vexa_meeting_api.meeting.tables.models import Meeting

        # 0. depleted — a cap <= 0 means NO bots allowed (0 is "depleted", never "unlimited");
        #    reject before touching the DB. Only ``None`` (no cap provided) skips the gate.
        if max_concurrent is not None and max_concurrent <= 0:
            raise MaxBotsExceeded(user_id, max_concurrent)

        # Per-user serialization: hold the advisory lock for the whole transaction.
        async with self._session_factory() as db, _account_lock(db, user_id):
            # 1. dedup — under the lock, an active row for (user, platform, native) blocks the spawn; a
            #    stale `requested` one has no bot, and this start ends it.
            ended = await _end_stale_in_room(db, user_id, platform, native_meeting_id)
            dup = (
                await db.execute(
                    select(Meeting.id).where(
                        Meeting.user_id == user_id,
                        Meeting.platform == platform,
                        Meeting.platform_specific_id == native_meeting_id,
                        Meeting.status.in_(_SEAT_STATUSES),
                    )
                )
            ).scalars().first()
            if dup is not None:
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}"
                )
            # 2. cap — count the user's active bots (browser_session excluded); reject the N+1th.
            #    (cap <= 0 was already rejected as depleted above.)
            await _require_free_seat(db, user_id, max_concurrent, exclude_meeting_id=exclude_meeting_id)
            # 2b. claim — a PLANNED row (intent status `idle`/`scheduled`, created by POST /meetings
            #     or calendar sync) for the SAME (user, platform, native) is UPGRADED in place instead
            #     of inserting a second row: without this, the unique partial index (which covers
            #     intent statuses too) would 409 the spawn. The planned analog of ``reopen_meeting``,
            #     atomic under the same advisory lock. Spawn keys merge OVER the planned data; the
            #     plan's `title` / `scheduled_at` / `workspace_id` / `auto_join` / `calendar_uid`
            #     survive — the plan, its workspace bind, and the transcript live on ONE row. A later
            #     calendar occurrence's `scheduled_at` does not: planned_claim.py.
            from sqlalchemy.orm.attributes import flag_modified

            claimable = (await db.execute(
                select(Meeting).where(
                    Meeting.user_id == user_id,
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                    Meeting.status.in_(("idle", "scheduled")),
                ).order_by(Meeting.created_at.desc()).limit(1).with_for_update()
            )).scalars().first()
            if claimable is not None:
                planned = dict(claimable.data) if isinstance(claimable.data, dict) else {}
                # A THIS-REQUEST dispatch supersedes an earlier stop ON THE PLAN. Legacy zombie rows
                # exist (a scheduled row a rev-193 DELETE flagged but never terminalized), and
                # claiming one with the flag still on it would make the spawn fence abort the very
                # bot the user just asked for. Post-fix a stop terminalizes the planned row, so it is
                # no longer claimable at all — this only ever meets rows an older build wrote.
                planned.pop("stop_requested", None)
                planned.pop(STOP_REQUESTED_AT, None)
                _claim_earlier_run(planned)
                claimable.status = "requested"
                claimable.end_time = None
                claimable.bot_container_id = None
                claimable.data = _mark_trail(claimed_plan_data(
                    planned, {**dict(data or {}), **newest_used(planned, data)},
                    claimed_at=claimed_at, preserve_schedule_until=preserve_planned_schedule_until))
                flag_modified(claimable, "data")
                if session_uid:
                    db.add(new_session(claimable.id, session_uid))
                await db.commit()
                await db.refresh(claimable)
                return {**_row_to_dict(claimable), "ended_stale": ended}
            # 3. insert — still inside the same txn/lock, so check+insert is atomic.
            m = Meeting(
                user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                status="requested", data=dict(data or {}),
            )
            db.add(m)
            try:
                if session_uid:
                    await db.flush()
                    db.add(new_session(m.id, session_uid))
                await db.commit()
            except IntegrityError as e:
                # The unique partial index backstop fired — a concurrent duplicate active row won the
                # race (e.g. a spawn in another process the advisory lock didn't cover). Treat as dedup.
                await db.rollback()
                raise DuplicateMeeting(
                    f"An active meeting already exists for {platform}/{native_meeting_id}"
                ) from e
            await db.refresh(m)
            return {**_row_to_dict(m), "ended_stale": ended}

    async def list_scheduled_meetings(self) -> list[dict]:
        """Every ``scheduled`` row with a joinable link (the auto-join sweep's candidate set —
        the time/toggle/backoff filtering is the sweep's pure ``due_rows``)."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.status == "scheduled",
                    Meeting.platform_specific_id.isnot(None),
                    Meeting.platform != "unknown",
                )
            )).scalars().all()
            return [_row_to_dict(m) for m in rows]

    async def list_live_meetings(self) -> list[dict]:
        """Every row a bot currently OWNS (``auto_join.LIVE_STATUSES``) with a joinable link — the
        auto-join sweep's duplicate-dispatch guard reads it to answer "is someone already in this
        room?" for a due row that a sibling row (manual send, un-adopted calendar import) covers."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting
        from vexa_meeting_api.bots.spawn.auto_join.sweep import LIVE_STATUSES

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.status.in_(LIVE_STATUSES),
                    ~stale_requested(),
                    Meeting.platform_specific_id.isnot(None),
                    Meeting.platform != "unknown",
                )
            )).scalars().all()
            return [_row_to_dict(m) for m in rows]

    async def get_meeting_by_session(self, *, session_uid) -> Optional[dict]:
        """The meeting a session belongs to, plus its LATEST session uid (``latest_session_uid``) — the
        Meet respawn decision (lifecycle/meet_respawn.py) acts only on the newest bot's report."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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

    async def list_meet_respawns(self) -> list:
        """Meet meetings still on their way in that carry a respawn block: ``[{id, block}]``. Reads the
        block only (never the whole ``data``), over the pre-lobby Google Meet rows."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting.id, Meeting.data["meet_respawn"])
                    .where(
                        Meeting.platform == "google_meet",
                        Meeting.status.in_(("requested", "joining")),
                        Meeting.data.has_key("meet_respawn"),
                    )
                )
            ).all()
        return [{"id": mid, "block": block} for mid, block in rows if isinstance(block, dict)]

    async def merge_meeting_data(self, meeting_id, patch: dict, *, quiet: bool = False) -> None:
        """Merge ``patch`` into ``meeting.data`` (a ``None`` value REMOVES the key) — the sweep's
        error/backoff stamping primitive. Row-locked; a missing row is a no-op. ``quiet`` leaves
        ``updated_at`` as it was."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id).with_for_update()
            )).scalars().first()
            if meeting is None:
                return
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            meeting.data = merge_data(data, patch)
            flag_modified(meeting, "data")
            if quiet and meeting.updated_at is not None:
                flag_modified(meeting, "updated_at")     # written as it is, so onupdate does not move it
            await db.commit()

    async def list_service_authority_sessions(self) -> list[dict]:
        """Active admitted sessions carrying the frozen generic authority identity."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.status.in_(("active", "needs_help")),
                    )
                )
            ).scalars().all()
            return [
                _row_to_dict(row)
                for row in rows
                if isinstance(row.data, dict)
                and isinstance(row.data.get("service_authority"), dict)
                and row.data["service_authority"].get("mode")
                in ("enforce", "observe")
            ]

    async def list_service_authority_debt_sessions(self) -> list[dict]:
        """Rows in any status still carrying unsettled fail-open debt.

        ``data @> {"service_authority": {"debt_open": true}}`` (served by the
        whole-column GIN index), so a meeting stopped by a catch-up deny, or
        ended during an outage, still has its remaining minutes replayed.
        """
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.data.contains(
                            {"service_authority": {"debt_open": True}}
                        ),
                    )
                )
            ).scalars().all()
            return [_row_to_dict(row) for row in rows]

    async def record_service_authority_decision(
        self,
        *,
        meeting_id,
        request,
        decision,
    ) -> bool:
        """Persist one request-bound boundary decision under a row lock."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("service_identity")
                != request.service_identity
            ):
                return False
            metadata = dict(metadata)
            boundary = request.boundary_at.isoformat()
            prior_boundary = metadata.get("last_boundary_at")
            if prior_boundary == boundary:
                if metadata.get("last_decision_id") != decision.decision_id:
                    raise ValueError(
                        "service-authority boundary decision conflicts"
                    )
                return False
            if prior_boundary:
                prior = datetime.fromisoformat(
                    prior_boundary.replace("Z", "+00:00")
                )
                if prior >= request.boundary_at:
                    return False
            metadata.update(decision.to_record())
            metadata["last_boundary_at"] = boundary
            metadata["last_decision_id"] = decision.decision_id
            # A real decision for a fail-open minute settles that debt entry.
            settle_debt_entry(metadata, boundary)
            if (
                decision.enforced
                and not decision.allow
                and decision.stop_scope == "billable_service"
            ):
                if row.status in ("active", "needs_help"):
                    metadata["teardown_confirmed"] = False
                    data["stop_requested"] = True
                    data[STOP_REQUESTED_AT] = datetime.now(timezone.utc).isoformat()
                    row.status = "stopping"
                else:
                    # A replayed debt minute of a row that is no longer live:
                    # the deny is recorded, there is nothing left to stop.
                    metadata["teardown_confirmed"] = True
                    metadata["teardown_skipped"] = "meeting_not_live"
            data["service_authority"] = metadata
            row.data = data
            flag_modified(row, "data")
            await db.commit()
            return True

    async def record_service_authority_debt(
        self,
        *,
        meeting_id,
        request,
    ) -> bool:
        """Book one fail-open minute as debt under a row lock.

        The boundary is NOT advanced: the next sweep asks the authority about
        the same minute again (same ``request_id``) and the matching decision
        removes the entry.  Returns whether the entry is new.
        """
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if not isinstance(metadata, dict):
                return False
            metadata = dict(metadata)
            if not book_debt_entry(metadata, request):
                return False
            data["service_authority"] = metadata
            row.data = data
            flag_modified(row, "data")
            await db.commit()
            return True

    async def list_service_authority_teardowns(self) -> list[dict]:
        """Durable stop intents that still lack a confirmed runtime teardown."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            rows = (
                await db.execute(
                    select(Meeting).where(
                        Meeting.status.in_((
                            "active",
                            "needs_help",
                            "stopping",
                        )),
                    )
                )
            ).scalars().all()
            out = []
            for row in rows:
                data = row.data if isinstance(row.data, dict) else {}
                metadata = data.get("service_authority")
                if (
                    isinstance(metadata, dict)
                    and metadata.get("enforced") is True
                    and metadata.get("allow") is False
                    and metadata.get("stop_scope")
                    == "billable_service"
                    and metadata.get("teardown_confirmed") is not True
                ):
                    out.append({
                        "id": row.id,
                        "bot_container_id": row.bot_container_id,
                        "decision_id": metadata.get("decision_id"),
                    })
            return out

    async def claim_service_authority_teardown(
        self,
        *,
        meeting_id,
        claim_id,
        claimed_at,
        lease_seconds,
    ) -> Optional[dict]:
        """Lease one stop intent under a row lock so replicas cannot race it."""
        from datetime import timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return None
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("enforced") is not True
                or metadata.get("allow") is not False
                or metadata.get("stop_scope") != "billable_service"
                or metadata.get("teardown_confirmed") is True
            ):
                return None
            metadata = dict(metadata)
            prior_claim = metadata.get("teardown_claim_id")
            prior_at = metadata.get("teardown_claimed_at")
            if prior_claim and prior_at:
                try:
                    prior_time = datetime.fromisoformat(
                        prior_at.replace("Z", "+00:00"),
                    ).astimezone(timezone.utc)
                except (TypeError, ValueError):
                    return None
                if (
                    claimed_at.astimezone(timezone.utc) - prior_time
                ).total_seconds() < lease_seconds:
                    return None
            metadata["teardown_claim_id"] = claim_id
            metadata["teardown_claimed_at"] = claimed_at.isoformat()
            data["service_authority"] = metadata
            row.data = data
            flag_modified(row, "data")
            await db.commit()
            return {
                "id": row.id,
                "bot_container_id": row.bot_container_id,
                "decision_id": metadata.get("decision_id"),
                "claim_id": claim_id,
            }

    async def confirm_service_authority_teardown(
        self,
        *,
        meeting_id,
        decision_id,
        claim_id,
    ) -> bool:
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.meeting.tables.models import Meeting

        async with self._session_factory() as db:
            row = (
                await db.execute(
                    select(Meeting)
                    .where(Meeting.id == meeting_id)
                    .with_for_update()
                )
            ).scalars().first()
            if row is None:
                return False
            data = dict(row.data) if isinstance(row.data, dict) else {}
            metadata = data.get("service_authority")
            if (
                not isinstance(metadata, dict)
                or metadata.get("decision_id") != decision_id
                or metadata.get("teardown_claim_id") != claim_id
                or metadata.get("teardown_confirmed") is True
            ):
                return False
            metadata = dict(metadata)
            metadata["teardown_confirmed"] = True
            metadata["teardown_claim_id"] = None
            metadata["teardown_claimed_at"] = None
            data["service_authority"] = metadata
            row.data = data
            flag_modified(row, "data")
            await db.commit()
            return True

    async def create_session(self, *, meeting_id, session_uid) -> None:
        async with self._session_factory() as db:
            db.add(new_session(meeting_id, session_uid))
            await db.commit()

    async def list_sessions(self, *, meeting_id) -> list:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import MeetingSession

        async with self._session_factory() as db:
            stmt = (
                select(MeetingSession.session_uid)
                .where(MeetingSession.meeting_id == meeting_id)
                .order_by(MeetingSession.session_start_time.asc(), MeetingSession.id.asc())
            )
            return [r for (r,) in (await db.execute(stmt)).all()]

    async def set_bot_container(self, *, meeting_id, bot_container_id) -> dict:
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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

    async def note_start(self, *, bot_container_id, heard) -> Optional[dict]:
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.bots.lifecycle.meet_respawn.decision import bot_not_heard
        from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession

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
        self, *, meeting_id, reason, failure_stage="requested",
        completion_reason="start_failed", data=None, only_if=None, unstarted_only=False, workload=None,
    ) -> Optional[dict]:
        """Mark a meeting ``failed`` BY ID (no session needed) — the spawn-time failure path (#718).

        A workload dead on arrival (kernel ``start_failed``) is refused BEFORE the ``MeetingSession``
        exists, so the session-keyed ``update_meeting_status`` cannot reach the row; this fails it
        directly, stamping the reason into ``data`` so ``GET /meetings`` and the terminal show WHY
        instead of leaving a ``requested`` row for the 5-minute reaper to flip reason-less. Row-locked;
        a missing row is a no-op."""
        from sqlalchemy import select

        from vexa_meeting_api.meeting.tables.models import Meeting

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


def runtime_caller_headers(token: Optional[str] = None) -> dict:
    """The runtime caller credential (``RUNTIME_API_TOKEN``) as request headers, for the httpx client
    every runtime.v1 call goes through. The runtime answers 401 to any other caller, so an empty
    token is refused here rather than discovered on the first spawn."""
    token = token if token is not None else os.getenv("RUNTIME_API_TOKEN", "")
    if not token:
        raise RuntimeError("the runtime caller credential (RUNTIME_API_TOKEN) is required")
    return {"Authorization": f"Bearer {token}"}


class HttpRuntimeClient:
    """``RuntimeClient`` over the runtime.v1 HTTP kernel (``POST /workloads``). 429 → QuotaExceeded;
    non-201 → SpawnFailed (parent ``_spawn_via_runtime_api``)."""

    def __init__(self, client, runtime_api_url: str):
        self._client = client
        self._url = runtime_api_url.rstrip("/")

    async def create_workload(self, spec: dict) -> dict:
        resp = await self._client.post(f"{self._url}/workloads", json=spec, timeout=30.0)
        if resp.status_code == 429:
            raise QuotaExceeded("runtime kernel: owner quota exceeded")
        if resp.status_code != 201:
            # The kind lets the 502 the user sees NAME the cause (e.g. an absent bot image, #718 C1 →
            # C2); the runtime's own log has the details.
            raise SpawnFailed(kind=runtime_fault.kind_of(resp.status_code, resp.content),
                              reference=spec["workloadId"], status=resp.status_code,
                              text_length=len(resp.content))
        body = resp.json()
        # Belt-and-suspenders (#718 C2): even a 201 must be a workload that actually STARTED. A kernel
        # that answers 201 with a dead body (state=stopped/destroyed, e.g. start_failed) is dead on
        # arrival — refuse it here too, so the adapter never trusts any kernel version's optimism.
        state = body.get("state")
        if state in ("stopped", "destroyed"):
            raise SpawnFailed(reference=spec["workloadId"], status=resp.status_code,
                              text_length=len(resp.content))
        return body

    async def delete_workload(self, workload_id: str) -> None:
        """Tear down a workload (``DELETE /workloads/{id}``) — teardown must be CONFIRMED.

        A 2xx means the kernel destroyed the workload (with kernel re-adoption that reaches the
        real container even across a runtime restart). A 404 raises ``WorkloadUnknown``: the kernel
        does not know the workload, so termination is UNCONFIRMED — a container may still be live
        (the orphaned-live-bot incident treated exactly this 404 as success). Any other error
        raises ``SpawnFailed``. Callers log loud and retry/backstop; they must never report a stop
        as done on these."""
        resp = await self._client.delete(
            f"{self._url}/workloads/{workload_id}",
            timeout=60.0,  # the kernel's graceful teardown can hold the request for its stop grace
        )
        if resp.status_code == 404:
            raise WorkloadUnknown(workload_id)
        if resp.status_code >= 400:
            raise SpawnFailed(kind=runtime_fault.RUNTIME_ERROR, reference=workload_id,
                              status=resp.status_code, text_length=len(resp.content))

    async def get_workload(self, workload_id: str) -> Optional[dict]:
        """Liveness probe (``GET /workloads/{id}``). 404 → the kernel does not TRACK the workload →
        ``None`` — which is NOT evidence the bot is gone (a recreated runtime forgets live bots);
        the reconcile sweep treats it as 'untracked: fail loud, do not reap'. Any other non-200
        raises (caller treats it as 'unknown, do not reap' — fail safe toward NOT killing a
        possibly-live meeting)."""
        resp = await self._client.get(f"{self._url}/workloads/{workload_id}", timeout=10.0)
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise SpawnFailed(kind=runtime_fault.RUNTIME_ERROR, reference=workload_id,
                              status=resp.status_code, text_length=len(resp.content))
        return resp.json()


def build_production_router(*, database_url: Optional[str] = None, runtime_api_url: Optional[str] = None):
    """Construct the bot-spawn router with real SQLAlchemy + httpx runtime adapters from env."""
    import httpx
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from vexa_meeting_api.machinery.infra.db import build_engine
    from vexa_meeting_api.bots.spawn.router import build_router

    database_url = database_url or os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/vexa"
    )
    runtime_api_url = runtime_api_url or os.getenv("RUNTIME_API_URL", "http://runtime:8090")

    engine = build_engine(database_url)  # #635: env-steered pool
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    http = httpx.AsyncClient(timeout=30.0, headers=runtime_caller_headers())
    return build_router(SqlAlchemyMeetingRepo(session_factory), HttpRuntimeClient(http, runtime_api_url))
