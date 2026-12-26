"""PastMeetings, the stand-in side."""
from __future__ import annotations

from datetime import datetime, timezone

from vexa_meeting_api.bots.spawn.fakes.meeting_rows import MeetingTable
from vexa_meeting_api.bots.spawn.room_memory import HISTORY_LIMIT


class InMemoryPastMeetings:
    """Implements `ports.past_meetings.PastMeetings`."""

    def __init__(self, table: MeetingTable) -> None:
        self._table = table

    async def room_history(self, platform: str, native_meeting_id: str, since: datetime) -> list:
        def created(m):
            t = datetime.fromisoformat(str(m["created_at"]).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        rows = [dict(m) for m in self._table.meetings.values()
                if m["platform"] == platform and m["native_meeting_id"] == native_meeting_id
                and created(m) >= since]
        return sorted(rows, key=lambda m: (created(m), m["id"]), reverse=True)[:HISTORY_LIMIT]

    async def recent_transcript_languages(self, user_id: int, meetings: int = 10) -> dict:
        """Empty: the stand-in table holds no transcript. A test of the languages gives its own."""
        return {}
