"""Holds and ages in memory, for tests. Mixed into the in-memory transcript store."""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.machinery.infra.instants import parse_instant
from vexa_meeting_api.meeting.retention.hold import LegalHoldActive, LegalHoldUnreadable
from vexa_meeting_api.meeting.retention.policy import is_past, shortest
from vexa_meeting_api.meeting.retention.sql import erased_row
from vexa_meeting_api.outputs.transcripts.ports import ARTIFACT_DELETION_FIELD, DELETE_WHEN_ENDED_FIELD, WAITS_FOR_HOLD


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


class InMemoryHoldCheck:
    """Uses ``_meetings`` of the class it is mixed into, and ``_holds``, a list of its own there."""

    #: Set to make every question about a hold fail.
    holds_unreadable = False

    def _in_force(self, user_id, meeting_id) -> bool:
        if self.holds_unreadable:
            raise LegalHoldUnreadable()
        row = self._meetings.get(meeting_id) or {}
        covers = {("meeting", str(meeting_id)), ("account", str(row.get("user_id", user_id))),
                  ("workspace", (row.get("data") or {}).get("workspace_id"))}
        return any(h["lifted_at"] is None and (h["scope"], h["target"]) in covers for h in self._holds)

    def _assert_not_held(self, user_id, meeting_id=None) -> None:
        mine = [mid for mid, m in self._meetings.items() if m["user_id"] == user_id]
        if any(self._in_force(user_id, mid) for mid in ([None, *mine] if meeting_id is None else [meeting_id])):
            raise LegalHoldActive()

    @asynccontextmanager
    async def deleting(self, user_id, meeting_id=None):
        self._assert_not_held(user_id, meeting_id)
        yield

    async def assert_not_held(self, user_id, meeting_id=None) -> None:
        self._assert_not_held(user_id, meeting_id)


class InMemoryRetention(InMemoryHoldCheck):
    """Uses the rows of the class it is mixed into, ``transcripts.fakes.InMemoryTranscriptStore``, and ``_ages``."""

    async def place_hold(self, scope, target, *, reason, placed_by, placed_as) -> dict:
        hold = {"id": len(self._holds) + 1, "scope": scope, "target": target, "reason": reason,
                "placed_by": placed_by, "placed_as": placed_as, "placed_at": _now(),
                "lifted_by": None, "lifted_at": None}
        self._holds.append(hold)
        of = {"meeting": lambda mid, m: mid, "account": lambda mid, m: m["user_id"],
              "workspace": lambda mid, m: (m.get("data") or {}).get("workspace_id")}[scope]
        covered = [m for mid, m in self._meetings.items() if str(of(mid, m)) == target]
        gone = [m for m in covered if ARTIFACT_DELETION_FIELD in (m.get("data") or {})]
        return {**hold, "meetings": len(covered), "meetings_deleted_before": len(gone)}

    async def lift_hold(self, hold_id, *, lifted_by) -> bool:
        for hold in self._holds:
            if hold["id"] == hold_id and hold["lifted_at"] is None:
                hold.update(lifted_by=lifted_by, lifted_at=_now())
                return True
        return False

    async def holds(self, *, hold_id=None, scope=None, target=None) -> list[dict]:
        asked = {k: v for k, v in (("id", hold_id), ("scope", scope), ("target", target)) if v is not None}
        return [dict(h) for h in reversed(self._holds) if all(h[k] == v for k, v in asked.items())]

    async def meeting_exists(self, meeting_id) -> bool:
        return meeting_id in self._meetings

    async def set_age(self, scope, target, days, *, set_by) -> None:
        if days is None:
            self._ages.pop((scope, target), None)
        else:
            self._ages[scope, target] = days

    async def ages(self) -> dict:
        return dict(self._ages)

    async def maybe_past(self, now, ages, default, *, after_id, limit) -> list[dict]:
        rows, days = [], shortest(ages, default)
        for mid, m in sorted(self._meetings.items()):
            ended = parse_instant(m.get("end_time") or m.get("start_time") or "")
            if (mid > after_id and m["status"] in ("completed", "failed") and is_past(ended, days, now)
                    and not self._erased_row(m)):
                rows.append({"id": mid, "user_id": m["user_id"], "ended": ended,
                             "workspace_id": (m.get("data") or {}).get("workspace_id"),
                             "held": self._in_force(m["user_id"], mid)})
        return rows[:limit]

    @staticmethod
    def _erased_row(m) -> bool:
        return ((m.get("data") or {}).get(ARTIFACT_DELETION_FIELD) or {}).get("state") == "completed"

    async def is_erased(self, meeting_id) -> bool:
        m = self._meetings.get(meeting_id)
        return m is None or (erased_row(m.get("data")) and not m["segments"])

    async def wait_for_hold(self, user_id, meeting_id) -> None:
        data = self._meetings[meeting_id]["data"]
        data[DELETE_WHEN_ENDED_FIELD] = {**(data.get(DELETE_WHEN_ENDED_FIELD) or {}), WAITS_FOR_HOLD: True}

    async def waiting_for_hold(self) -> list[dict]:
        return [{"id": mid, "user_id": m["user_id"]} for mid, m in sorted(self._meetings.items())
                if m["status"] in ("completed", "failed")
                and ((m.get("data") or {}).get(DELETE_WHEN_ENDED_FIELD) or {}).get(WAITS_FOR_HOLD)
                and not self._erased_row(m) and not self._in_force(m["user_id"], mid)]
