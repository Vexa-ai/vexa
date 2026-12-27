"""SweepListings, the Postgres side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

from vexa_meeting_api.bots.spawn.auto_join.sweep import LIVE_STATUSES
from vexa_meeting_api.bots.spawn.ports.meeting_rows import WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.sql.meeting_rows import _row_to_dict
from vexa_meeting_api.bots.spawn.stop_timing import (
    BOT_WROTE_AT, quiet_since, reconcile_grace_for_status, STOP_REQUESTED_AT,
)
from vexa_meeting_api.meeting.tables.stale_requested import stale_requested
from vexa_meeting_api.meeting.tables.models import Meeting, MeetingSession
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES


class SqlSweepListings:
    """Implements `ports.sweep_listings.SweepListings`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def list_stale_stopping(self, *, older_than_seconds: float) -> list[tuple[int, str, Optional[str]]]:
        """Meetings stuck in ``stopping`` longer than ``older_than_seconds`` — with their latest
        session_uid AND ``bot_container_id``. The stop-reconcile backstop completes these (the bot was
        told to leave but never sent its own terminal callback) AND kills the workload (CC6), since an
        ACTIVE bot that missed the fire-and-forget leave is an orphan until torn down. Returns
        ``[(meeting_id, session_uid, bot_container_id), …]`` (bot_container_id may be ``None``)."""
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
        self,
        *,
        stop_grace: float,
        active_grace: float,
        preactive_grace: Optional[float] = None,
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
        async with self._session_factory() as db:
            return [(mid, bcid or None) for mid, bcid in (await db.execute(
                select(Meeting.id, Meeting.bot_container_id).where(stale_requested()).order_by(Meeting.id)
            )).all()]

    async def list_workloads_left(self) -> list[tuple[int, str]]:
        """``[(meeting_id, workload)]`` a new start left behind with the row it ended (``WORKLOAD_LEFT``)."""
        async with self._session_factory() as db:
            return [(mid, workload) for mid, workload in (await db.execute(
                select(Meeting.id, Meeting.data[WORKLOAD_LEFT].astext)
                .where(Meeting.data.has_key(WORKLOAD_LEFT)).order_by(Meeting.id)
            )).all()]

    async def list_scheduled_meetings(self) -> list[dict]:
        """Every ``scheduled`` row with a joinable link (the auto-join sweep's candidate set —
        the time/toggle/backoff filtering is the sweep's pure ``due_rows``)."""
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

    async def list_waiting_for_admission(self) -> list[dict]:
        """``{id, trail, told_again}`` of every bot in a waiting room whose meeting has a webhook address. Reads
        the two blocks only, never the whole ``data``."""
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.data["status_transition"], Meeting.data["waiting_told_again"].astext)
                .where(Meeting.status == "awaiting_admission", Meeting.data["webhook_url"].astext != "")
                .order_by(Meeting.id)
            )).all()
        return [{"id": mid, "trail": trail, "told_again": told} for mid, trail, told in rows]

    async def list_meet_respawns(self) -> list:
        """Meet meetings still on their way in that carry a respawn block: ``[{id, block}]``. Reads the
        block only (never the whole ``data``), over the pre-lobby Google Meet rows."""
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
