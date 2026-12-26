"""Who asked to be left out of a meeting, over the tables. ``refusals.py`` decides what is kept."""
from __future__ import annotations

from datetime import timezone

from vexa_meeting_api.outputs.transcripts import refusals
from vexa_meeting_api.outputs.transcripts.ports import REFUSED_SPEAKERS_FIELD
from vexa_meeting_api.outputs.transcripts.segment_time import utc_now

#: The Redis set of meetings somebody asked to be left out of, so that the loop need not read the table to find them.
REFUSED_KEY = "meetings:somebody_refused"


class SqlRefusals:
    """The part of the store that keeps a refusal. Uses the session factory, the Redis and ``change_silencing`` (one
    change of a row's ``data`` under its lock) of the class it is mixed into."""

    async def remember_refusal(self, meeting_id, name) -> None:
        await self._change_refusals(meeting_id, lambda data: refusals.remembered(data, name))
        if self._redis is not None:
            await self._redis.sadd(REFUSED_KEY, str(int(meeting_id)))

    async def forget_refusal(self, meeting_id, name) -> None:
        await self._change_refusals(meeting_id, lambda data: refusals.forgotten(data, name))

    async def _change_refusals(self, meeting_id, change) -> None:
        await self.change_silencing(meeting_id, lambda data: (change(data), None))

    async def refusals_noted(self, *, search=False) -> list:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        noted = set() if self._redis is None else {int(m) for m in await self._redis.smembers(REFUSED_KEY)}
        if search:
            async with self._session_factory() as db:
                noted |= set((await db.execute(
                    select(Meeting.id).where(Meeting.data.has_key(REFUSED_SPEAKERS_FIELD)))).scalars().all())
        return sorted(noted)

    async def refusals_settled(self, meeting_id) -> None:
        if self._redis is not None:
            await self._redis.srem(REFUSED_KEY, str(int(meeting_id)))

    async def refusals_of(self, meeting_id) -> "dict | None":
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription

        async with self._session_factory() as db:
            meeting = (await db.execute(select(Meeting).where(Meeting.id == int(meeting_id)))).scalars().first()
            if meeting is None:
                return None
            data = meeting.data if isinstance(meeting.data, dict) else {}
            said_by = (await db.execute(select(Transcription.speaker).where(
                Transcription.meeting_id == meeting.id).distinct())).scalars().all()
            ended = meeting.end_time
            return {"user_id": meeting.user_id, "status": meeting.status, "names": refusals.names(data),
                    "seen": refusals.seen_names(data) | set(said_by),
                    "ended_s_ago": None if ended is None else (utc_now() - _aware(ended)).total_seconds()}


def _aware(at):
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)
