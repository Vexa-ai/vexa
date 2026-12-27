"""SweepListings, the stand-in side."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.bots.spawn.auto_join.sweep import LIVE_STATUSES
from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.ports.meeting_rows import WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.stop_timing import quiet_since, reconcile_grace_for_status
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES


class InMemorySweepListings:
    """Implements `ports.sweep_listings.SweepListings`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def list_stale_stopping(self, *, older_than_seconds: float) -> list[tuple[int, str, Optional[str]]]:
        now = datetime.now(timezone.utc)
        out = []
        for m in self._table.meetings.values():
            since = quiet_since("stopping", m.get("updated_at"), m.get("data"), older_than_seconds)
            session = self._table.latest_session(m["id"])
            if m["status"] != "stopping" or since is None or session is None:
                continue
            if (now - since).total_seconds() >= older_than_seconds:
                out.append((m["id"], session["session_uid"], m.get("bot_container_id")))
        return out

    async def list_stale_nonterminal(
        self,
        *,
        stop_grace: float,
        active_grace: float,
        preactive_grace: Optional[float] = None,
    ) -> list[tuple[int, str, str, Optional[str], bool]]:
        """In-memory mirror of the SQL adapter's general reconcile query. A row is stale once its age
        (now - ``updated_at``) passes its per-status grace (``reconcile_grace_for_status`` — the SAME
        policy the SQL adapter reads, so the two listings cannot drift). Rows carry a static created/
        updated timestamp, so a test sets ``updated_at`` (or leaves it in the past) to mark a row
        stale; a row whose ``updated_at`` is recent is NOT listed."""
        non_terminal = BOT_RUNNING_STATUSES
        now = datetime.now(timezone.utc)
        out: dict = {}
        # latest session per meeting (mirror the SQL adapter's MeetingSession.id desc)
        for s in reversed(self._table.sessions):
            mid = s["meeting_id"]
            if mid in out:
                continue
            row = self._table.meetings.get(mid)
            if row is None or row["status"] not in non_terminal:
                continue
            stop_req = bool(row.get("data", {}).get("stop_requested"))
            grace = reconcile_grace_for_status(
                row["status"], stop_grace, active_grace, preactive_grace, stop_requested=stop_req
            )
            u = quiet_since(row["status"], row.get("updated_at"), row.get("data"), grace)
            if u is None:
                continue
            if (now - u).total_seconds() < grace:
                continue
            out[mid] = (row["status"], s["session_uid"], row.get("bot_container_id"), stop_req)
        return [(mid, st, sid, bcid, sr) for mid, (st, sid, bcid, sr) in out.items()]

    async def list_unstarted(self) -> list[tuple[int, Optional[str]]]:
        return [(m["id"], m.get("bot_container_id") or None) for m in self._table.meetings.values()
                if self._table.is_stale_requested(m)]

    async def list_workloads_left(self) -> list[tuple[int, str]]:
        return [(m["id"], m["data"][WORKLOAD_LEFT]) for m in self._table.meetings.values()
                if WORKLOAD_LEFT in (m.get("data") or {})]

    async def list_scheduled_meetings(self) -> list[dict]:
        return [
            dict(m) for m in self._table.meetings.values()
            if m["status"] == "scheduled"
            and m["native_meeting_id"] is not None
            and m["platform"] not in (None, "", "unknown")
        ]

    async def list_live_meetings(self) -> list[dict]:
        return [
            dict(m) for m in self._table.meetings.values()
            if m["status"] in LIVE_STATUSES
            and m["native_meeting_id"] is not None
            and m["platform"] not in (None, "", "unknown")
        ]

    async def list_waiting_for_admission(self) -> list[dict]:
        return [
            {"id": m["id"], "trail": m["data"].get("status_transition"), "told_again": m["data"].get("waiting_told_again")}
            for m in self._table.meetings.values()
            if m["status"] == "awaiting_admission" and (m.get("data") or {}).get("webhook_url")
        ]

    async def list_meet_respawns(self) -> list:
        return [
            {"id": m["id"], "block": dict(m["data"]["meet_respawn"])}
            for m in self._table.meetings.values()
            if m.get("platform") == "google_meet" and m["status"] in ("requested", "joining")
            and isinstance((m.get("data") or {}).get("meet_respawn"), dict)
        ]
