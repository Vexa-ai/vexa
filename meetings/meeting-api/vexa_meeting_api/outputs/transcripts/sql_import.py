"""Words that did not come from a live bot: an import, an upload, a recording transcribed again."""
from __future__ import annotations

from datetime import timezone
from typing import Optional

from vexa_meeting_api.meeting.retention.hold import assert_not_held
from vexa_meeting_api.meeting.sharing.sql import owned_by
from vexa_meeting_api.outputs.transcripts import voices_record
from vexa_meeting_api.outputs.transcripts.ports import SPEAKERS_ERASED_FIELD
from vexa_meeting_api.outputs.transcripts.segment_time import iso_utc, utc_now
from vexa_meeting_api.outputs.transcripts.sql_segments import (
    segment_upsert_rows, speech_rows_of, transcribed_since, write_segment_rows,
)

#: By the primary key first: ``end_time`` has no index, and a meeting of the last day is among the newest rows.
MEETINGS_WITH_GAPS_SQL = """
    SELECT id, user_id FROM meetings
    WHERE id > (SELECT coalesce(max(id), 0) - 5000 FROM meetings)
      AND status IN ('completed', 'failed') AND end_time > :after
      AND jsonb_typeof(data->'transcript_gaps') = 'array' AND data->'transcript_gaps' <> '[]'::jsonb
      AND data->>'transcription_provider' = 'vexa'
      AND data->'artifact_deletion' IS NULL
      AND data->'speakers_erased' IS NULL AND data->'refused_speakers' IS NULL
      AND jsonb_typeof(data->'recordings') = 'array' AND data->'recordings' <> '[]'::jsonb
      AND coalesce(data->'gap_fill'->>'done', 'false') <> 'true'
      AND coalesce(data->'gap_fill'->>'next_at', '') <= :now
    ORDER BY end_time LIMIT :most
"""


class SqlTranscriptImport:
    """The import part of the store. Uses the session factory of the class it is mixed into."""

    async def complete_transcript_import(self, user_id, meeting_id, *, segments, started_at,
                                        ended_at, source, session_uid) -> "Optional[dict]":
        """Land an imported transcript on the caller's row and COMPLETE it — see
        ``ports.complete_transcript_import`` for the contract.

        ONE transaction, under the same per-user advisory lock ``create_planned_meeting`` and
        ``annotate_meeting`` take, so an import serializes against a concurrent spawn/calendar-sync
        on the same user rather than racing it. Inside it: the row lock, the idempotency check, the
        segment upsert, the status/window write. Either the meeting is completed WITH its words or
        neither happened — a half-import (segments under a `scheduled` row) is exactly the shape
        that made the list read "MEETING · UPCOMING" over a finished call.

        ``start_time``/``end_time`` are written NAIVE UTC, matching the columns (an aware datetime is
        an asyncpg DataError here — see ``update_meeting_status`` in ``bots/spawn/sql/status_by_session.py``).
        """
        from sqlalchemy import bindparam, func, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription
        from vexa_meeting_api.outputs.transcripts.import_ import IN_FLIGHT_STATUSES

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == mid, owned_by(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            # Owner-scoped: a row that is not the caller's answers exactly like one that does not
            # exist, so this route is no existence oracle — the rule the by-id share mint follows.
            if meeting is None:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            prior = data.get("transcript_import")
            if isinstance(prior, dict) and prior.get("session_uid") == session_uid:
                # The SAME import, again. Nothing is written — not the segments, not the window.
                # A second call is a no-op that reports what the first one did.
                return {
                    "meeting_id": mid, "imported": False, "status": meeting.status,
                    "segments_imported": int(prior.get("segments") or 0),
                    "start_time": iso_utc(meeting.start_time),
                    "end_time": iso_utc(meeting.end_time),
                    "session_uid": session_uid, "source": prior.get("source") or source,
                    "imported_at": prior.get("imported_at"),
                }
            if meeting.status in IN_FLIGHT_STATUSES:
                return {"error": "conflict", "status": meeting.status}
            if data.get(SPEAKERS_ERASED_FIELD):
                return {"error": "speaker_erased"}
            if meeting.status in ("completed", "failed"):
                await assert_not_held(db, meeting)      # it writes over the words, the start and the end

            rows = segment_upsert_rows(mid, segments)
            await write_segment_rows(db, rows)

            meeting.status = "completed"
            meeting.start_time = started_at.astimezone(timezone.utc).replace(tzinfo=None)
            meeting.end_time = ended_at.astimezone(timezone.utc).replace(tzinfo=None)
            # The provenance, not a completion_reason. `completion_reason` is a BOT fact — why a run
            # ended — and no bot ran here; writing one would be the double claiming to be a
            # recording. `transcript_import` says what actually happened, and any reader can tell an
            # imported meeting from a captured one by asking for it.
            data["transcript_import"] = {
                "source": source, "session_uid": session_uid, "segments": len(rows),
                "started_at": iso_utc(meeting.start_time),
                "ended_at": iso_utc(meeting.end_time),
                "imported_at": utc_now().isoformat().replace("+00:00", "Z"),
            }
            # The same delivery marker a terminal transition writes (#807), counted the same way —
            # SELECT COUNT over the durable rows, so it reports what is really in the table rather
            # than what this call believes it wrote.
            data["segments_captured"] = (await db.execute(
                select(func.count()).select_from(Transcription).where(Transcription.meeting_id == mid)
            )).scalar() or 0
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            await db.refresh(meeting)
            return {
                "meeting_id": mid, "imported": True, "status": meeting.status,
                "segments_imported": len(rows),
                "segments_captured": data["segments_captured"],
                "start_time": iso_utc(meeting.start_time),
                "end_time": iso_utc(meeting.end_time),
                "platform": meeting.platform,
                "native_meeting_id": meeting.platform_specific_id,
                "session_uid": session_uid, "source": source,
                "imported_at": data["transcript_import"]["imported_at"],
            }

    async def start_transcription_run(self, user_id, meeting_id, *, lease_sec, counted=True) -> dict:
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts import transcription_run
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key
        from vexa_meeting_api.outputs.transcripts.models import Meeting

        # A segment still in the live hash is stored after this check, and would come back beside the
        # new transcript.
        if self._redis is not None and await self._redis.hlen(segments_hash_key(meeting_id)):
            return {"refused": "unsaved"}
        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id), owned_by(Meeting, user_id)).with_for_update()
            )).scalars().first()
            if meeting is None:
                return {"refused": "not_found"}
            data = dict(meeting.data or {})
            refused = transcription_run.refusal(meeting.status, data, utc_now(), counted=counted)
            if refused:
                return {"refused": refused}
            run = data[transcription_run.FIELD] = transcription_run.started(
                data, utc_now(), lease_sec, counted=counted)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"run_id": run["id"]}

    async def speech_rows(self, meeting_id) -> dict:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts import transcription_run
        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            start, data = (await db.execute(
                select(Meeting.start_time, Meeting.data).where(Meeting.id == int(meeting_id)))).one()
            return {
                "rows": await speech_rows_of(db, int(meeting_id)),
                "started_at": start.replace(tzinfo=start.tzinfo or timezone.utc).timestamp() if start else None,
                "run": (data or {}).get(transcription_run.FIELD) or {},
                "voices": (data or {}).get(voices_record.SHOWN) or {},
                "voices_lines": (data or {}).get(voices_record.LINES) or {},
            }

    async def _finish_transcription_run(self, meeting_id, run_id, outcome, *, segments=None,
                                        replaced=None) -> "Optional[str]":
        from sqlalchemy import delete, select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts import transcription_run
        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update()
            )).scalars().first()
            data = dict(meeting.data or {}) if meeting else {}
            if meeting is None or not transcription_run.holds(meeting.status, data, run_id):
                return transcription_run.lost_because(data)
            if voices_record.refused_by_no(data, outcome):
                return "withdrawn"
            if segments is not None:
                if await speech_rows_of(db, meeting.id) != replaced:
                    return "changed"
                await db.execute(delete(Transcription).where(
                    Transcription.meeting_id == meeting.id, Transcription.source.is_distinct_from("chat")))
                await write_segment_rows(db, segment_upsert_rows(meeting.id, segments))
            for key in (voices_record.SHOWN, voices_record.LINES):
                if key in outcome:
                    data[key] = outcome.pop(key)
            data[transcription_run.FIELD] = transcription_run.finished(
                data[transcription_run.FIELD], utc_now(), **outcome)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return None

    async def replace_transcript(self, meeting_id, run_id, segments, *, replaced, outcome) -> "Optional[str]":
        refused = await self._finish_transcription_run(
            meeting_id, run_id, {"state": "done", "segments": len(segments), **outcome},
            segments=segments, replaced=replaced)
        if refused is None:
            kept = {s["segment_id"] for s in segments}
            await self._remember_withdrawn(meeting_id, [r["segment_id"] for r in replaced if r["segment_id"] not in kept])
        return refused

    async def fail_transcription_run(self, meeting_id, run_id, reason) -> None:
        await self._finish_transcription_run(meeting_id, run_id, {"state": "failed", "reason": reason})

    async def refuse_voices(self, user_id, meeting_id) -> "Optional[dict]":
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id), owned_by(Meeting, user_id)).with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            data = dict(meeting.data or {})
            back = voices_record.restored(await speech_rows_of(db, meeting.id), data)
            if back:
                await write_segment_rows(db, segment_upsert_rows(meeting.id, back))
            data[voices_record.SHOWN] = voices_record.withdrawn(utc_now())
            data.pop(voices_record.LINES, None)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"lines_restored": len(back), "voices": data[voices_record.SHOWN]}

    async def note_voices(self, meeting_id, state) -> bool:
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update())).scalars().first()
            if meeting is None:
                return False
            data = dict(meeting.data or {})
            shown = data.get(voices_record.SHOWN) or {}
            if shown.get("state") == "withdrawn":
                return False
            data[voices_record.SHOWN] = {**shown, "names": shown.get("names") or {}, "state": state}
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return True

    async def meetings_with_gaps(self, ended_after, now, *, most=20) -> list:
        from sqlalchemy import text

        async with self._session_factory() as db:
            rows = (await db.execute(text(MEETINGS_WITH_GAPS_SQL), {
                "after": ended_after.replace(tzinfo=None), "now": now.isoformat().replace("+00:00", "Z"),
                "most": most})).all()
        return [{"id": r.id, "user_id": r.user_id} for r in rows]

    async def _change_gap_fill(self, meeting_id, change, rows=()) -> "Optional[dict]":
        """Write what ``change(status, data)`` returns, and ``rows``, under the row's lock; None writes nothing, and
        so do rows that a transcript made on request has by now."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update()
            )).scalars().first()
            data = change(meeting.status, dict(meeting.data or {})) if meeting else None
            if data is None:
                return None
            if rows:
                if await transcribed_since(db, meeting.id, min(r["start"] for r in rows)):
                    return None
                await write_segment_rows(db, segment_upsert_rows(meeting.id, rows))
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return data

    async def transcribed_since(self, meeting_id, moment) -> bool:
        async with self._session_factory() as db:
            return await transcribed_since(db, int(meeting_id), moment)

    async def start_gap_fill(self, meeting_id, now, *, lease_sec) -> "Optional[dict]":
        from vexa_meeting_api.outputs.transcripts import gap_fill
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        if self._redis is not None and await self._redis.hlen(segments_hash_key(meeting_id)):
            return None
        data = await self._change_gap_fill(
            meeting_id, lambda status, data: gap_fill.begun(status, data, now, lease_sec))
        return data and {"run_id": data[gap_fill.FIELD]["run"]["id"], "gaps": data[gap_fill.GAPS],
                         "fill": data[gap_fill.FIELD]}

    async def fail_gap_fill(self, meeting_id, run_id) -> None:
        from vexa_meeting_api.outputs.transcripts import gap_fill

        await self._change_gap_fill(meeting_id, lambda status, data: gap_fill.failed(status, data, run_id))

    async def save_gap_fill(self, meeting_id, run_id, fill, *, rows, gaps, heard_in) -> bool:
        from vexa_meeting_api.outputs.transcripts import gap_fill

        return await self._change_gap_fill(
            meeting_id, lambda status, data: gap_fill.filled(status, data, run_id, fill, gaps, heard_in), rows) is not None

    async def fail_upload(self, meeting_id, fault) -> "Optional[dict]":
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.outputs.transcripts.import_ import failed_upload

        async with self._session_factory() as db:
            m = (await db.execute(
                select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update()
            )).scalars().first()
            data = failed_upload(m.platform, m.status, dict(m.data or {}), fault) if m else None
            if data is None:
                return None
            m.status, m.data, m.end_time = "failed", data, utc_now().replace(tzinfo=None)
            flag_modified(m, "data")
            await db.commit()
            await db.refresh(m)
            return self._planned_row(m)

    async def fail_overdue_uploads(self, now) -> list:
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting
        from vexa_meeting_api.outputs.transcripts.import_ import upload_overdue

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.data).where(Meeting.platform == "upload", Meeting.status == "idle")
            )).all()
        failed = [await self.fail_upload(mid, {"source": "upload", "kind": "interrupted"})
                  for mid, data in rows if upload_overdue(dict(data or {}), now)]
        return [row for row in failed if row]
