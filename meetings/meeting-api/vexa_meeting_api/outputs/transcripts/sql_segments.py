"""The rows of ``transcriptions`` and the shape a segment has in each place: stored, live, served."""
from __future__ import annotations

from datetime import datetime, timezone

from vexa_meeting_api.outputs.transcripts.segment_time import EPOCH_THRESHOLD_S, iso_utc


def fill_absolute_times(segments: list, base) -> None:
    """Fill each segment's ``absolute_start_time``/``absolute_end_time`` (in place) when a producer
    didn't supply them, so a renderer that keys on absolute time shows the segment.

    ``start``/``end`` carry TWO semantics by producer: a RELATIVE offset into the meeting (the carve —
    small seconds-since-start, bounded by the 4h ceiling) OR an ABSOLUTE epoch-seconds wall-clock (the
    live pipeline — ~1.78e9). Doing ``base + start`` unconditionally treated an absolute epoch as a
    relative offset and added it to ``base`` → year ~2083 (2026 + 56.5 years). Discriminate by
    magnitude: at/above ``EPOCH_THRESHOLD_S`` the value is already absolute — use it directly; below,
    anchor the relative offset to ``base`` (the meeting start)."""
    from datetime import timedelta

    for s in segments:
        if s.get("absolute_start_time") or s.get("start") is None:
            continue
        try:
            st = float(s["start"])
            en = float(s["end"]) if s.get("end") is not None else st
        except (TypeError, ValueError):
            continue
        if st >= EPOCH_THRESHOLD_S:
            s["absolute_start_time"] = iso_utc(datetime.fromtimestamp(st, timezone.utc))
            s["absolute_end_time"] = iso_utc(datetime.fromtimestamp(en, timezone.utc))
        elif base is not None:
            s["absolute_start_time"] = iso_utc(base + timedelta(seconds=st))
            s["absolute_end_time"] = iso_utc(base + timedelta(seconds=en))


def segment_to_api(seg: dict) -> dict:
    """Map a stored/Redis segment to an api.v1 ``TranscriptionSegment`` (start/end/text/language
    required; the optional fields ride along)."""
    out = {
        "start": seg.get("start", seg.get("start_time", 0.0)),
        "end": seg.get("end", seg.get("end_time", 0.0)),
        "text": seg.get("text", ""),
        "language": seg.get("language"),
    }
    for k in ("speaker", "speaker_key", "speaker_from", "completed", "segment_id", "source", "absolute_start_time",
              "absolute_end_time", "created_at"):
        if seg.get(k) is not None:
            out[k] = seg[k]
    return out


# The ONE definition of a durable transcript write. Two callers reach it — the db-writer's flush
# of a live meeting's redis hash (``upsert_segments``) and the import route's
# ``complete_transcript_import`` — and a second copy of this statement would be a second place to
# get the segment identity wrong. Keyed on ``(meeting_id, segment_id)`` (the partial unique index
# ``ix_transcription_meeting_segment``): a re-write lands as an UPDATE, never a duplicate row.
SEGMENT_UPSERT_SQL = """
    INSERT INTO transcriptions (meeting_id, start_time, end_time, text, speaker, language, session_uid, segment_id, source, created_at)
    VALUES (:mid, :start, :end, :text, :speaker, :lang, :uid, :segid, :source, :created)
    ON CONFLICT (meeting_id, segment_id) WHERE segment_id IS NOT NULL
    DO UPDATE SET text = EXCLUDED.text, speaker = EXCLUDED.speaker,
                  start_time = EXCLUDED.start_time, end_time = EXCLUDED.end_time,
                  language = EXCLUDED.language, source = EXCLUDED.source,
                  created_at = EXCLUDED.created_at
"""


def persisted_segment(row) -> dict:
    """A ``transcriptions`` row → the stored-segment dict ``segment_to_api`` maps. A durable row is
    confirmed by construction (only completed segments are flushed)."""
    return {
        "start": row.start_time, "end": row.end_time, "text": row.text,
        "language": row.language, "speaker": row.speaker,
        "segment_id": row.segment_id, "completed": True,
        "source": getattr(row, "source", None),
    }


def segment_upsert_rows(meeting_id, segments) -> "list[dict]":
    """Normalize a batch of segments into the bind-parameter rows ``SEGMENT_UPSERT_SQL`` takes.
    A segment with no ``segment_id`` is skipped (0.12 ingest guarantees one; a legacy stray is
    skipped, not guessed) and an unparseable start/end likewise. ``source`` is carried, so a chat line
    is still a chat line once it is durable. A character no row can hold is replaced, and a value longer
    than its column is cut: one of them would fail the write of the whole batch, and of every later one with it."""
    from datetime import datetime as _dt

    from vexa_meeting_api.machinery.infra.storable import text as storable
    from vexa_meeting_api.outputs.transcripts.one_speaker import NAME_ROOM

    def held(value, most=None):
        return None if value is None else storable(value, most)

    rows = []
    for seg in segments:
        sid = seg.get("segment_id")
        if not sid:
            continue
        try:
            start = float(seg.get("start", seg.get("start_time", 0.0)) or 0.0)
            end = float(seg.get("end", seg.get("end_time", start)) or start)
        except (TypeError, ValueError):
            continue
        if end < start:
            start, end = end, start
        rows.append({
            "mid": int(meeting_id), "start": start, "end": end,
            "text": storable(seg.get("text") or ""), "speaker": held(seg.get("speaker"), NAME_ROOM),
            "lang": held(seg.get("language"), 10), "uid": held(seg.get("session_uid")),
            "segid": storable(sid), "source": held(seg.get("source"), 32), "created": _dt.utcnow(),
        })
    return rows


async def speech_rows_of(db, meeting_id: int) -> "list[dict]":
    """The meeting's stored rows but its chat, in the shape ``segment_upsert_rows`` writes back. A row
    stored without a segment id gets one, since that write needs it."""
    from sqlalchemy import select

    from vexa_meeting_api.outputs.transcripts.models import Transcription

    rows = (await db.execute(
        select(Transcription).where(
            Transcription.meeting_id == meeting_id, Transcription.source.is_distinct_from("chat"),
        ).order_by(Transcription.start_time, Transcription.id)
    )).scalars().all()
    return [{"segment_id": r.segment_id or f"row:{r.id}", "start": r.start_time, "end": r.end_time,
             "text": r.text, "speaker": r.speaker, "language": r.language, "session_uid": r.session_uid,
             "source": r.source} for r in rows]


async def transcribed_since(db, meeting_id: int, moment: float) -> bool:
    """Whether a transcript made on request from the recording was stored after ``moment`` (epoch seconds). One
    stored before it belongs to an earlier run of the meeting and cannot hold what was said later."""
    from sqlalchemy import select

    from vexa_meeting_api.outputs.transcripts.models import Transcription

    after = datetime.fromtimestamp(moment, timezone.utc).replace(tzinfo=None)
    return (await db.execute(select(Transcription.id).where(
        Transcription.meeting_id == meeting_id, Transcription.source == "deferred", Transcription.created_at >= after,
    ).limit(1))).first() is not None


async def write_segment_rows(db, rows) -> None:
    """Execute the upsert for every row on an ALREADY-OPEN session, committing nothing. The caller
    owns the transaction — which is how the import writes the segments and completes the row in one."""
    from sqlalchemy import text as sql_text  # lazy: not needed for the in-memory fakes

    stmt = sql_text(SEGMENT_UPSERT_SQL)
    for row in rows:
        await db.execute(stmt, row)
