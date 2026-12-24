"""Silencing one person in a recording, over the tables. ``outputs/silence/record.py`` decides what is written."""
from __future__ import annotations

from vexa_meeting_api.meeting.retention.hold import assert_not_held
from vexa_meeting_api.outputs.transcripts.ports import SILENCING_FIELD

#: The Redis set of meetings with a silencing to do, so that the loop need not read the table to find them.
TO_SILENCE_KEY = "recordings:to_silence"


class SqlSilencing:
    """The part of the store that keeps a silencing. Uses the session factory and the Redis of the class it is mixed
    into."""

    async def change_silencing(self, meeting_id, change, *, destroys=False):
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if destroys:
                await assert_not_held(db, meeting)
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            left, result = change(data)
            if left != data:
                meeting.data = left
                flag_modified(meeting, "data")
                await db.commit()
            return result

    async def note_silencing(self, meeting_id) -> None:
        if self._redis is not None:
            await self._redis.sadd(TO_SILENCE_KEY, str(int(meeting_id)))

    async def silencing_settled(self, meeting_id) -> None:
        if self._redis is not None:
            await self._redis.srem(TO_SILENCE_KEY, str(int(meeting_id)))

    async def silencings_noted(self) -> list:
        if self._redis is None:
            return []
        return sorted(int(m) for m in await self._redis.smembers(TO_SILENCE_KEY))

    async def find_silencings(self) -> list:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.silence.record import UNFINISHED
        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            return list((await db.execute(
                select(Meeting.id).where(Meeting.data.has_key(SILENCING_FIELD),
                                         Meeting.data[SILENCING_FIELD]["state"].astext.in_(UNFINISHED))
                .order_by(Meeting.id))).scalars().all())
