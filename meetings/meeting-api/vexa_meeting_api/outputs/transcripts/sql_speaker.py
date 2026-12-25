"""Taking one person's words out of a finished meeting, over the tables. ``one_speaker`` decides what is theirs."""
from __future__ import annotations

from vexa_meeting_api.meeting.retention.hold import assert_not_held
from vexa_meeting_api.meeting.sharing.sql import deletable
from vexa_meeting_api.outputs.transcripts import one_speaker, transcription_run
from vexa_meeting_api.outputs.transcripts.cursor import retracted_key
from vexa_meeting_api.outputs.transcripts.ports import SPEAKERS_ERASED_FIELD, erased_meeting_cache_keys
from vexa_meeting_api.outputs.transcripts.segment_time import utc_now


class SqlSpeakerErase:
    """The part of the store that forgets a speaker. Uses the session factory and the Redis of the class it is
    mixed into."""

    async def begin_speaker_erase(self, user_id, meeting_id, name, *, all_with_this_name, silence=None,
                                  account=False) -> dict:
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.silence import record
        from vexa_meeting_api.outputs.transcripts.sql_segments import speech_rows_of

        unsaved = await self._has_unsaved_segments(meeting_id)
        async with self._session_factory() as db:
            meeting, refused = await self._erasable(db, user_id, meeting_id, name, all_with_this_name, account)
            if refused or unsaved:
                return {"refused": refused or "unsaved"}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            begun = {"run": data.get(transcription_run.FIELD) or {}}
            if silence is None:
                return begun
            left, answer = record.planned(data, await speech_rows_of(db, meeting.id), silence["earlier"], name,
                                          silence["store"], utc_now())
            if left != data:
                meeting.data = left
                flag_modified(meeting, "data")
                await db.commit()
            return answer if answer.get("refused") else {**begun, **answer}

    async def erase_speaker(self, user_id, meeting_id, name, *, all_with_this_name, run, versions,
                            version_segments, scrubbed_before, silencing=None, account=False) -> dict:
        from sqlalchemy import delete, select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.silence import record
        from vexa_meeting_api.outputs.transcripts.models import Transcription

        unsaved = await self._has_unsaved_segments(meeting_id)
        async with self._session_factory() as db:
            meeting, refused = await self._erasable(db, user_id, meeting_id, name, all_with_this_name, account)
            if refused or unsaved:
                return {"refused": refused or "unsaved"}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if (data.get(transcription_run.FIELD) or {}) != run:
                return {"refused": "changed"}
            stored, data = data, record.after_words_erased(data, utc_now(), silencing)
            if data is None:
                return {"refused": "changed"}
            rows = [dict(r) for r in (await db.execute(
                select(Transcription.segment_id, Transcription.speaker, Transcription.source)
                .where(Transcription.meeting_id == meeting.id).order_by(Transcription.start_time, Transcription.id)
            )).mappings().all()]
            theirs = [r for r in rows if one_speaker.is_said_by(name, r)]
            if theirs:
                # By the spellings that were stored: one name can be written with composed characters or without.
                spellings = sorted({r["speaker"] for r in theirs})
                await db.execute(delete(Transcription).where(
                    Transcription.meeting_id == meeting.id, Transcription.speaker.in_(spellings)))
            before = {"id": meeting.id, "user_id": meeting.user_id, "platform": meeting.platform,
                      "native_meeting_id": meeting.platform_specific_id, "data": stored}
            left, answer = one_speaker.outcome(
                data, rows, theirs, utc_now(), name=name, versions=versions, version_segments=version_segments,
                scrubbed_before=scrubbed_before)
            if theirs or left != stored:
                meeting.data = left
                flag_modified(meeting, "data")
                await db.commit()
        return {**answer, "row": before, "silencing": record.shown(left)}

    async def forget_live_transcript(self, meeting_id, segment_ids) -> None:
        if self._redis is None:
            return
        keys = [k for k in erased_meeting_cache_keys(meeting_id) if k != retracted_key(meeting_id)]
        await self._redis.delete(*keys)
        await self._redis.srem("active_meetings", str(meeting_id))
        await self._remember_withdrawn(meeting_id, segment_ids)

    async def speaker_was_erased(self, meeting_id) -> bool:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            return bool((await db.execute(select(Meeting.data.has_key(SPEAKERS_ERASED_FIELD)).where(
                Meeting.id == int(meeting_id)))).scalars().first())

    async def _has_unsaved_segments(self, meeting_id) -> bool:
        """Whether live segments are still to be stored: one of them would come back after the erase."""
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        return self._redis is not None and bool(await self._redis.hlen(segments_hash_key(meeting_id)))

    async def _erasable(self, db, user_id, meeting_id, name, all_with_this_name, account) -> tuple:
        """The row, locked, and why nothing may be taken out of it, or None."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        meeting = (await db.execute(
            select(Meeting).where(Meeting.id == int(meeting_id), deletable(Meeting, user_id, account)).with_for_update()
        )).scalars().first()
        if meeting is None:
            return None, "not_found"
        data = meeting.data if isinstance(meeting.data, dict) else {}
        refused = one_speaker.refusal(meeting.status, data, utc_now(), name, all_with_this_name=all_with_this_name)
        if refused is None:
            await assert_not_held(db, meeting)
        return meeting, refused
