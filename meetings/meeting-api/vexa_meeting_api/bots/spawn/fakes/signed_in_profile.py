"""SignedInProfile, the stand-in side."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.ports.meeting_rows import WORKLOAD_LEFT
from vexa_meeting_api.bots.spawn.ports.seats import SEAT_STATUSES


class InMemorySignedInProfile:
    """Implements `ports.signed_in_profile.SignedInProfile`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def find_active_by_userdata(self, userdata_s3_path: str) -> Optional[dict]:
        for m in self._table.meetings.values():
            if (
                (m["status"] in SEAT_STATUSES or WORKLOAD_LEFT in (m.get("data") or {}))
                and m.get("data", {}).get("auth_userdata_path") == userdata_s3_path
            ):
                return dict(m)
        return None

    async def count_active_by_userdata(
        self,
        userdata_s3_path: str,
        exclude_meeting_id: Optional[int] = None,
    ) -> int:
        return sum(1 for m in self._table.meetings.values()
                   if (m["status"] in (*SEAT_STATUSES, "stopping") or WORKLOAD_LEFT in (m.get("data") or {}))
                   and m.get("data", {}).get("auth_userdata_path") == userdata_s3_path
                   and (exclude_meeting_id is None or m.get("id") != exclude_meeting_id))

    async def latest_auth_session(self, userdata_s3_path: str) -> Optional[dict]:
        # self._table.sessions is append-ordered, i.e. session-start order.
        for s in reversed(self._table.sessions):
            m = self._table.meetings.get(s["meeting_id"])
            if m is not None and (m.get("data") or {}).get("auth_userdata_path") == userdata_s3_path:
                return {"meeting_id": m["id"], "session_uid": s["session_uid"], "status": m["status"],
                        "end_time": m.get("end_time"), "updated_at": m.get("updated_at")}
        return None
