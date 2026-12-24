"""One stop of one room, as its ordered steps.

The person pressed stop once and means the meeting: every row they have for the room is stopped, not only the
newest. A second bot still in the waiting room would otherwise walk in after they said no.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from fastapi import BackgroundTasks

from vexa_meeting_api.bots.commands import CommandPublisher, NoActiveMeeting, active_rows, require_platform
from vexa_meeting_api.bots.lifecycle.occurrence import TERMINAL_STATUSES
from vexa_meeting_api.bots.lifecycle.stop.commands import leave_command_channel, leave_command_payload
from vexa_meeting_api.bots.lifecycle.stop.endings import PLANNED_STATUSES, cancel_planned, end_unstarted
from vexa_meeting_api.bots.lifecycle.stop.errors import CommandBusUnavailable
from vexa_meeting_api.bots.lifecycle.stop.intent import mark_stop_requested
from vexa_meeting_api.bots.lifecycle.stop.ports import StopRows, Workloads
from vexa_meeting_api.bots.lifecycle.stop.teardown import named_by_stale, reread, spawn_teardown, teardown_stopped
from vexa_meeting_api.machinery.infra.logs import log_event


@dataclass
class MeetingStop:
    """The stop over its ports. One object serves the DELETE route and the meeting delete."""

    rows: StopRows
    publisher: CommandPublisher
    workloads: Optional[Workloads] = None
    system_webhook_sink: Any = None

    async def stop_meeting(self, user_id: int, platform: str, native_meeting_id: str,
                           background: Optional[BackgroundTasks] = None) -> dict:
        """Stop every bot the caller has in the room and answer `stopping`.

        Raises UnsupportedPlatform, NoActiveMeeting or CommandBusUnavailable.
        """
        require_platform(platform)
        rows = await active_rows(self.rows, user_id, platform, native_meeting_id)
        if not rows:
            raise NoActiveMeeting()
        pending = _not_yet_stopped(rows)
        if not pending:
            await self._finish_redelivered_stop(rows)
            raise NoActiveMeeting()

        cancelled, live = await self._cancel_plans(pending)
        siblings = _siblings(pending, live)
        live = await self._record_intent(live)
        stale = named_by_stale(row for row in rows if row["id"] in {r["id"] for r in live})
        await self._tell_bots_to_leave(live, stale)
        self._tear_down_after_answer(background, live, stale)

        if siblings:
            log_event(
                "stop_evicted_siblings", audience="operator", level="warning", span="bots.stop",
                fields={"meeting_id": pending[0]["id"], "evicted": siblings,
                        "native_meeting_id": native_meeting_id},
            )
        # `also_stopped` and `cancelled` are always present: "none" is never confused with a missing key.
        return {
            "status": "stopping",
            "meeting_id": pending[0]["id"],
            "native_meeting_id": native_meeting_id,
            "also_stopped": siblings,
            "cancelled": [row["id"] for row in cancelled],
        }

    async def _finish_redelivered_stop(self, rows: list[dict]) -> None:
        """A second stop publishes nothing. It only ends a row an earlier stop flagged that still has no
        session, and tears down a stale workload."""
        for row in rows:
            if row.get("status") == "requested":
                await end_unstarted(self.rows, row)
        spawn_teardown(self.rows, self.workloads, [], named_by_stale(rows))

    async def _cancel_plans(self, pending: list[dict]) -> tuple[list[dict], list[dict]]:
        """Cancel the planned rows; answers (cancelled, live). A plan that a start took between the read and
        the write has a bot now and joins the live rows."""
        cancelled: list[dict] = []
        live = [row for row in pending if row.get("status") not in PLANNED_STATUSES]
        for row in pending:
            if row.get("status") not in PLANNED_STATUSES:
                continue
            if await cancel_planned(self.rows, row):
                cancelled.append(row)
                continue
            fresh = await reread(self.rows, row)
            if fresh.get("status") not in PLANNED_STATUSES and fresh.get("status") not in TERMINAL_STATUSES:
                live.append(fresh)
        return cancelled, live

    async def _record_intent(self, live: list[dict]) -> list[dict]:
        """Flag every live row before anything is published, so a failed publish still leaves each row
        attributed to the user. Returns the rows that have not ended meanwhile.

        A `requested` row with neither session nor workload has no bot to ask, and ends here. One that names a
        workload ends in the teardown, once that workload is known to be gone.
        """
        marked = [await mark_stop_requested(self.rows, row, self.system_webhook_sink) for row in live]
        live = [row for row in marked if row.get("status") not in TERMINAL_STATUSES]
        for row in live:
            if row.get("status") == "requested":
                await end_unstarted(self.rows, row)
        return live

    async def _tell_bots_to_leave(self, live: list[dict], stale: dict) -> None:
        """Publish one leave command per row, each on that bot's own channel.

        When the command bus is down the teardown still starts: an error answer runs no background task.
        """
        try:
            for row in live:
                await self.publisher.publish(leave_command_channel(row["id"]),
                                             json.dumps(leave_command_payload(row["id"])))
        except Exception as e:  # noqa: BLE001
            spawn_teardown(self.rows, self.workloads, live, stale)
            raise CommandBusUnavailable() from e

    def _tear_down_after_answer(self, background: Optional[BackgroundTasks], live: list[dict], stale: dict) -> None:
        """The teardown waits out the runtime's stop grace, which is longer than callers wait for this route,
        and it never decides the answer. A meeting delete has no request to run it after."""
        if background is not None:
            background.add_task(teardown_stopped, self.rows, self.workloads, list(live), stale)
        else:
            spawn_teardown(self.rows, self.workloads, live, stale)


def _not_yet_stopped(rows: list[dict]) -> list[dict]:
    """The rows no earlier stop has flagged. Asked per row: a bot started after the first stop must still be
    taken down by the second."""
    return [row for row in rows if not (row.get("data") or {}).get("stop_requested")]


def _siblings(pending: list[dict], live: list[dict]) -> list:
    """The other running bots this stop takes down, by meeting id."""
    live_ids = {row["id"] for row in live}
    return [row["id"] for row in pending[1:] if row["id"] in live_ids]
