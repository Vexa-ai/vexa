"""What is noted on a meeting's row: title, notes and metadata, linked documents, and who was there."""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.meeting.record.docs import remove_doc, upsert_doc
from vexa_meeting_api.meeting.record.retained_context import observed_names, stated_names
from vexa_meeting_api.meeting.retention.hold import assert_not_held, loses
from vexa_meeting_api.meeting.sharing.sql import owned_by


class SqlMeetingAnnotations:
    """The annotation part of the store. Uses the session factory of the class it is mixed into."""

    async def get_meeting_participants(self, user_id, platform, native_meeting_id) -> Optional[dict]:
        """OWNER-scoped (``ports.TranscriptStore.get_meeting_participants``). ONE session, two reads:
        the newest owned row's ``data['attendees']`` (the calendar invitation's ATTENDEE lines), and
        DISTINCT ``transcriptions.speaker`` for that row ordered by FIRST utterance.

        The speaker read is a grouped aggregate, NOT a segment fetch: a long meeting has thousands of
        rows and this endpoint wants at most a few dozen names, so ``GROUP BY speaker`` keeps the
        response bounded by the cast rather than by the transcript's length (the #584 lesson — never
        let a per-meeting response grow with the meeting)."""
        from sqlalchemy import func, select

        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(
                    owned_by(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(Meeting.created_at.desc()).limit(1)
            )).scalars().first()
            if meeting is None:
                return None  # → 404. NOT an empty roster: the caller owns no such meeting.
            data = meeting.data if isinstance(meeting.data, dict) else {}
            rows = (await db.execute(
                select(Transcription.speaker, func.min(Transcription.start_time).label("first_at"))
                .where(
                    Transcription.meeting_id == meeting.id,
                    Transcription.speaker.isnot(None),
                )
                .group_by(Transcription.speaker)
                .order_by(func.min(Transcription.start_time))
            )).all()
            attendees = data.get("attendees")
            return {
                "meeting_id": meeting.id,
                "invited": attendees if isinstance(attendees, list) else [],
                "speakers": [r[0] for r in rows if isinstance(r[0], str) and r[0].strip()],
                "observed": observed_names(data),
                "stated": stated_names(data),
            }

    async def _mutate_docs(self, user_id, platform, native_meeting_id, mutator, *, meeting_id=None):
        """Owner-scoped atomic read→modify→write of ``meeting.data['docs']`` under ONE
        ``SELECT … FOR UPDATE`` row lock. Returns the updated docs list, or ``None`` when the
        user owns no such meeting."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    owned_by(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            if meeting_id is not None:
                stmt = stmt.where(Meeting.id == meeting_id)
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            docs = mutator(list(data.get("docs", [])))
            if loses(data.get("docs", []), docs):
                await assert_not_held(db, meeting)
            data["docs"] = docs
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return docs

    async def connect_doc(self, user_id, platform, native_meeting_id, doc, *, meeting_id=None):
        return await self._mutate_docs(
            user_id, platform, native_meeting_id, lambda docs: upsert_doc(docs, doc), meeting_id=meeting_id
        )

    async def disconnect_doc(self, user_id, platform, native_meeting_id, path, *, meeting_id=None):
        return await self._mutate_docs(
            user_id, platform, native_meeting_id, lambda docs: remove_doc(docs, path), meeting_id=meeting_id
        )

    async def annotate_meeting(self, user_id, meeting_id, *, title=None,
                               metadata=None, notes=None) -> "Optional[dict]":
        """Caller-owned annotations on a row in ANY status (see ports.annotate_meeting).

        Modelled on ``attach_calendar_source``, not on ``update_planned_meeting``: nothing written
        here is read by the dispatch pipeline, so there is no FSM to fight and no status check."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, owned_by(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None

            # `title` lives in the data blob, NOT as a column — same place update_planned_meeting
            # puts it. Both writes therefore go through `data`, and both need flag_modified.
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            touched = False

            if title is not None:
                cleaned = (title or "").strip()[:512]
                if cleaned:
                    data["title"] = cleaned
                else:
                    data.pop("title", None)   # empty string clears it
                touched = True

            if metadata is not None:
                touched = True
                # ALWAYS a merge. A caller can only ever affect keys it names — an explicit null
                # deletes exactly one. There is no whole-object replace, so nothing a writer never
                # saw can be destroyed by it.
                current = data.get("metadata")
                merged = dict(current) if isinstance(current, dict) else {}
                for k, v in metadata.items():
                    if v is None:
                        merged.pop(k, None)
                    else:
                        merged[k] = v
                # Bound the MERGED result, never the patch alone: a cap on each write is not a cap
                # at all when writes merge. Refuse rather than truncate — silently storing part of
                # what a caller sent is a worse failure than telling them it did not fit.
                from vexa_meeting_api.meeting.record.projection import check_metadata_bounds
                reason = check_metadata_bounds(merged)
                if reason:
                    return {"error": "metadata_too_large", "detail": reason}
                data["metadata"] = merged

            if notes is not None:
                touched = True
                if notes:
                    data["notes"] = str(notes)[:200000]
                else:
                    data.pop("notes", None)

            if touched:
                if loses(meeting.data or {}, data):
                    await assert_not_held(db, meeting)
                meeting.data = data
                flag_modified(meeting, "data")

            await db.commit()
            await db.refresh(meeting)
            return self._planned_row(meeting)
