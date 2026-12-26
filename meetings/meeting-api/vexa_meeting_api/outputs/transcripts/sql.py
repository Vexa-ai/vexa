"""The transcript store over the tables, with the words in flight read from Redis.

SQLAlchemy is imported inside the methods, so that the package can be imported and tested with the
stand-ins without it.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.machinery.infra.declared_settings import settings
from vexa_meeting_api.meeting.record.sql_annotate import SqlMeetingAnnotations
from vexa_meeting_api.meeting.record.sql_delete import SqlMeetingDeletion
from vexa_meeting_api.meeting.record.sql_list import SqlMeetingList
from vexa_meeting_api.meeting.record.sql_planned import SqlPlannedMeetings
from vexa_meeting_api.meeting.retention.sql import SqlRetention
from vexa_meeting_api.meeting.sharing import access_list as share_access
from vexa_meeting_api.meeting.sharing.sql import SqlShareStore, owned_by
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.outputs.transcripts.cursor import (
    RETRACTED_TTL_SEC, changed_after, changed_since, iso, retracted_key,
)
from vexa_meeting_api.outputs.transcripts.ports import (
    ARTIFACT_DELETION_FIELD, SPEAKERS_ERASED_FIELD, takes_no_more_words,
)
from vexa_meeting_api.outputs.transcripts.segment_time import in_time_order, iso_utc, utc_now
from vexa_meeting_api.outputs.transcripts.sql_import import SqlTranscriptImport
from vexa_meeting_api.outputs.transcripts.sql_refusals import SqlRefusals
from vexa_meeting_api.outputs.transcripts.sql_search import SqlTranscriptSearch
from vexa_meeting_api.outputs.transcripts import voices_record
from vexa_meeting_api.outputs.transcripts.sql_segments import (
    fill_absolute_times, persisted_segment, segment_to_api, segment_upsert_rows, write_segment_rows,
)
from vexa_meeting_api.outputs.transcripts.sql_speaker import SqlSpeakerErase
from vexa_meeting_api.outputs.transcripts.sql_silencing import SqlSilencing

log = logging.getLogger("meeting_api.collector.adapters")


def _text(v):
    return v.decode() if isinstance(v, bytes) else v


def _running_then_newest(meeting) -> tuple:
    """The order in which a link's meetings are read: one a bot is in comes before the ended and the planned
    ones, and among equals the newest."""
    from sqlalchemy import case

    return (case((meeting.status.in_(sorted(BOT_RUNNING_STATUSES)), 0), else_=1),
            meeting.created_at.desc(), meeting.id.desc())


class SqlAlchemyTranscriptStore(
    SqlShareStore, SqlMeetingList, SqlPlannedMeetings, SqlMeetingAnnotations,
    SqlMeetingDeletion, SqlRetention, SqlTranscriptSearch, SqlTranscriptImport,
    SqlSpeakerErase, SqlSilencing, SqlRefusals,
):
    """``TranscriptStore`` over a SQLAlchemy-async ``session_factory`` (the ``meetings`` /
    ``transcriptions`` tables; recordings/notes live in ``meeting.data`` JSONB — NO separate
    table)."""

    def __init__(self, session_factory, redis_client=None):
        self._session_factory = session_factory
        # The live Redis hash of in-flight segments (``meeting:{id}:segments``) is merged on read
        # in prod; the merge helper is kept here when a client is provided.
        self._redis = redis_client
        # numeric meeting_id → (native_meeting_id, platform). The id→native map is immutable for a
        # meeting row, so cache it forever once resolved (bounded by the live meeting set).
        self._native_cache: dict[int, tuple[str, str]] = {}
        # Meeting ids whose transcript takes no more words. That is one-way, so a positive answer is
        # cached for the life of the process; a negative one never is.
        self._erased: set[int] = set()

    async def get_transcript_gaps(self, meeting_id) -> list:
        """The stored ``meeting.data.transcript_gaps`` report of an ALREADY-AUTHORIZED row (the caller
        resolved it through ``get_transcript``/``get_transcript_by_id``). ``[]`` when none."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return []
        from sqlalchemy import select  # lazy: not needed for the in-memory fakes

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            data = (await db.execute(select(Meeting.data).where(Meeting.id == mid))).scalars().first()
        gaps = data.get("transcript_gaps") if isinstance(data, dict) else None
        return list(gaps) if isinstance(gaps, list) else []

    async def transcript_erased(self, meeting_id) -> bool:
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return False
        if mid in self._erased:
            return True
        from sqlalchemy import select  # lazy: not needed for the in-memory fakes

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            data = (await db.execute(select(Meeting.data).where(Meeting.id == mid))).scalars().first()
        erased = takes_no_more_words(data)
        if erased:
            self._erased.add(mid)
        return erased

    async def erased_meeting_ids(self) -> "list[int]":
        """Every meeting row carrying the deletion stamp, oldest first — the operator sweep's input
        (``erased_feed_sweep``). Served by the ``data`` GIN index."""
        from sqlalchemy import select  # lazy: not needed for the in-memory fakes

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            rows = await db.execute(
                select(Meeting.id).where(Meeting.data.has_key("artifact_deletion")).order_by(Meeting.id))
            return [int(mid) for mid in rows.scalars().all()]

    async def native_for(self, meeting_id) -> "Optional[tuple[str, str]]":
        """Resolve a NUMERIC meeting_id → (native_meeting_id, platform) from the meetings table.

        Cross-user (the collector is the trusted internal segment consumer — it owns the mapping and
        is NOT user-scoped): the agent-api live-transcript relay re-keys numeric→native off this, so a
        meeting's segments reach the terminal's native channel regardless of which user owns it. Cached
        because the pair is immutable per row. Returns None if the id is unknown (caller keeps numeric)."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        if mid in self._native_cache:
            return self._native_cache[mid]
        from sqlalchemy import select  # lazy: not needed for the in-memory fakes

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        async with self._session_factory() as db:
            m = (await db.execute(select(Meeting).where(Meeting.id == mid))).scalars().first()
            if not m or not m.platform_specific_id:
                return None
            pair = (m.platform_specific_id, m.platform or "google_meet")
            self._native_cache[mid] = pair
            return pair

    # #508: the transcript doc is built in TWO phases so the (possibly slow) Redis merge never
    # happens while a Postgres backend sits idle-in-transaction. Phase 1 (_transcript_pg_part) runs
    # INSIDE the session: it does all DB work and snapshots the row fields to plain values. The
    # caller then EXITS the session block — ending the transaction and returning the connection to
    # the pool — and only THEN calls phase 2 (_merge_live_segments), which awaits Redis with no DB
    # session in scope. The response is byte-identical to the old single-pass build; only the
    # transaction scope changes. (See C2's tx-scope gate, which enforces this shape for good.)
    async def _transcript_pg_part(self, db, meeting, since=None) -> "tuple[dict, dict, list]":
        """DB-ONLY half: SELECT the persisted ``transcriptions`` for this row and SNAPSHOT every
        meeting-row field the response needs into plain values — all while the session is live.
        Returns ``(snap, seg_by_id, order)``. Nothing here awaits a non-DB backend, so the caller's
        transaction stays scoped to Postgres statements only (#508).

        The row fields are copied to a plain dict on purpose: after the session closes, touching an
        expired ORM attribute raises ``MissingGreenlet`` — the same reason ``bots/spawn/sql``
        snapshots before returning."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Transcription

        seg_stmt = select(Transcription).where(Transcription.meeting_id == meeting.id)
        if since is not None:
            # The upsert sets created_at again on every flush, so it is the row's last change
            # (naive UTC). A row without one is always sent.
            seg_stmt = seg_stmt.where(
                Transcription.created_at.is_(None)
                | (Transcription.created_at >= since.astimezone(timezone.utc).replace(tzinfo=None)))
        seg_rows = (await db.execute(seg_stmt)).scalars().all()
        data = meeting.data if isinstance(meeting.data, dict) else {}
        # Postgres-persisted segments (the background db-writer flush path).
        seg_by_id: dict = {}
        order: list = []
        for r in seg_rows:
            s = segment_to_api(persisted_segment(r))
            sid = s.get("segment_id") or f"pg-{len(order)}"
            if sid not in seg_by_id:
                order.append(sid)
            seg_by_id[sid] = s
        voices_record.mark_lines(seg_by_id, data)
        # Snapshot every field the response body reads, INSIDE the live session (see docstring).
        snap = {
            "id": meeting.id,
            "platform": meeting.platform,
            "platform_specific_id": meeting.platform_specific_id,
            "status": meeting.status,
            "start_time": meeting.start_time,
            "end_time": meeting.end_time,
            "created_at": meeting.created_at,
            "data": data,
        }
        return snap, seg_by_id, order

    async def _merge_live_segments(
        self, pg: "tuple[dict, dict, list]", *, viewer_is_owner: bool, since=None,
    ) -> dict:
        """POST-SESSION half: merge the LIVE Redis in-flight hash, sort, derive absolute times, and
        assemble the api.v1 ``TranscriptionResponse`` dict. NO database session is open here — this
        is where the (possibly slow) Redis await happens, so it can never pin a pooled connection or
        hold a snapshot/transaction open (the #508 fix).

        This is a RESPONSE edge, so ``data`` goes through ``project_response_data``: calendar sources
        reduced to their identity + policy keys (the raw ICS event snapshot is sweep state, not anyone's
        transcript), credential material dropped for everyone, and the owner's private configuration
        dropped for everyone but the owner — this read authorizes a transcript-share recipient and a
        bound-workspace member too, not only the owner.

        ``viewer_is_owner`` is REQUIRED (no default) because both callers already know it: the
        native-keyed read constrains ``Meeting.user_id == user_id`` in SQL, and the by-id read
        evaluates an explicit owner branch inside its authorization check. Passing the decision down
        beats re-deriving it here, where the caller's ``user_id`` is not even in scope."""
        from vexa_meeting_api.meeting.record.projection import project_response_data, visible_recordings

        snap, seg_by_id, order = pg
        data = snap["data"]
        # Merge the LIVE Redis hash of in-flight segments (``meeting:{id}:segments``) — the source
        # of truth before/until the db-writer flush. The carve had dropped this merge, so a transcript
        # whose segments are still only in Redis (every short/just-finished meeting) read as EMPTY.
        if self._redis is not None:
            try:
                raw = await self._redis.hgetall(f"meeting:{snap['id']}:segments")
                for v in (raw.values() if isinstance(raw, dict) else []):
                    try:
                        seg = json.loads(v.decode() if isinstance(v, (bytes, bytearray)) else v)
                    except Exception:
                        continue
                    if not changed_since(seg.get("updated_at"), since):
                        continue
                    s = segment_to_api(seg)
                    sid = s.get("segment_id") or f"rh-{len(order)}"
                    if sid not in seg_by_id:
                        order.append(sid)
                    seg_by_id[sid] = s
            except Exception:
                pass
        meeting_start = snap["start_time"] or snap["created_at"]
        segments = in_time_order((seg_by_id[k] for k in order), meeting_start)
        # The dashboard's renderer SKIPS any segment without absolute_start_time
        # (use-vexa-websocket.ts: `if (!seg.absolute_start_time) continue`). Derive it when a producer
        # didn't supply it, so the historical transcript renders. See `fill_absolute_times`.
        fill_absolute_times(segments, meeting_start)
        return {
            "id": snap["id"],
            "platform": snap["platform"],
            "native_meeting_id": snap["platform_specific_id"],
            "constructed_meeting_url": (data.get("constructed_meeting_url")),
            "status": snap["status"],
            "start_time": iso_utc(snap["start_time"]),
            "end_time": iso_utc(snap["end_time"]),
            "recordings": visible_recordings(data, viewer_is_owner=viewer_is_owner),
            "notes": data.get("notes"),
            "data": project_response_data(data, viewer_is_owner=viewer_is_owner),
            "segments": segments,
        }

    async def get_transcript(self, user_id, platform, native_meeting_id, since=None) -> Optional[dict]:
        from sqlalchemy import select  # lazy: SQLAlchemy not needed for the in-memory fakes

        from vexa_meeting_api.outputs.transcripts.models import Meeting  # local re-export of the admin-api models

        async with self._session_factory() as db:
            # The running one of the caller's meetings on the link, or else the newest, whose transcript
            # is not deleted: the rule authorize_subscribe applies to every reader of a link.
            owned = (await db.execute(
                select(Meeting.id, Meeting.data["artifact_deletion"]).where(
                    owned_by(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(*_running_then_newest(Meeting))
            )).all()
            meeting = None
            for mid, deletion in owned:
                if share_access.deleted({"artifact_deletion": deletion}):
                    continue
                # Read again whole: a meeting deleted since the list was read gives way to the next one.
                row = (await db.execute(select(Meeting).where(Meeting.id == mid))).scalars().first()
                if row is not None and not share_access.deleted(row.data if isinstance(row.data, dict) else {}):
                    meeting = row
                    break
            if meeting is None:
                return None
            pg = await self._transcript_pg_part(db, meeting, since)
        # Session closed (transaction ended, connection returned to pool) BEFORE the Redis merge (#508).
        # The SELECT above constrains ``Meeting.user_id == user_id``, so a row reached through this
        # path is by construction the caller's own — the native-keyed read has no share branch.
        return await self._merge_live_segments(pg, viewer_is_owner=True, since=since)

    async def get_transcript_by_id(self, user_id, meeting_id, member_workspaces=None,
                                   since=None) -> Optional[dict]:
        """Exact-row transcript for ``meeting.id == meeting_id``, authorized by the SAME three-way rule as
        authorize_subscribe: (a) owner, (b) member of the bound workspace, (c) redeemed a transcript-share
        link (``data.transcript_viewers``). Any other caller → ``None`` (→ 404), so it can never leak an
        unrelated tenant's transcript (P0) while letting a shared recipient load the durable feed."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        async with self._session_factory() as db:
            meeting = (await db.execute(select(Meeting).where(Meeting.id == mid))).scalars().first()
            if not meeting:
                return None
            data = meeting.data if isinstance(meeting.data, dict) else {}
            if share_access.deleted(data):
                return None
            # The one access rule (share_access.access_of: a owner · c transcript-share · b bound
            # workspace member), the same one /link/events and /signal answer by; never written out here.
            access = share_access.access_of(meeting.user_id, data, user_id, member_workspaces)
            if access is None:
                return None
            pg = await self._transcript_pg_part(db, meeting, since)
        # Session closed (transaction ended, connection returned to pool) BEFORE the Redis merge (#508).
        # The response projection reuses the label above — the SAME decision that authorized this
        # read decides which tier of the blob it may carry, so the two can never disagree.
        return await self._merge_live_segments(pg, viewer_is_owner=access == share_access.OWNER,
                                               since=since)

    async def retracted_segments(self, meeting_id) -> "dict[str, str]":
        """The segments withdrawn lately and when: a deleted segment has no row to report it."""
        if self._redis is None:
            return {}
        raw = await self._redis.hgetall(retracted_key(meeting_id))
        text = lambda v: v.decode() if isinstance(v, (bytes, bytearray)) else str(v)  # noqa: E731
        return {text(k): text(v) for k, v in (raw or {}).items()}

    async def authorize_subscribe(self, user_id, platform, native_meeting_id, member_workspaces=None, *,
                                  meeting_id=None) -> Optional[int]:
        """Authorize a live-transcript subscribe → the meeting ROW id, or None. TWO branches:
        (a) OWNERSHIP (unchanged) — the meeting's owner may always subscribe;
        (b) MEMBERSHIP (Lane A) — any meeting BOUND (``data.workspace_id``) to a shared workspace the
            caller is a member of. ``member_workspaces`` is the caller's workspace-id set (gateway-injected
            x-user-workspaces). The binding IS the authorization: a member of the bound workspace sees the
            feed. Native-id collisions across tenants are handled by scanning candidates and matching the
            binding, never by picking a row blindly. A link used for several meetings names the one a bot is
            in, or else the newest, among those the caller may read whose transcript is not deleted. With
            ``meeting_id`` only that row is asked about."""
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        order = _running_then_newest(Meeting)
        on_link = [Meeting.platform == platform, Meeting.platform_specific_id == native_meeting_id]
        if meeting_id is not None:
            on_link.append(Meeting.id == meeting_id)
        async with self._session_factory() as db:
            owned = (await db.execute(
                select(Meeting.id, Meeting.data["artifact_deletion"]).where(
                    owned_by(Meeting, user_id), *on_link,
                ).order_by(*order)
            )).all()
            for mid, deletion in owned:
                if not share_access.deleted({"artifact_deletion": deletion}):
                    return mid  # (a) owner
            rows = (await db.execute(
                select(Meeting.id, Meeting.data["workspace_id"], Meeting.data["transcript_viewers"],
                       Meeting.data["artifact_deletion"]).where(*on_link).order_by(*order)
            )).all()
            for mid, workspace_id, viewers, deletion in rows:
                if share_access.deleted({"artifact_deletion": deletion}):
                    continue
                if member_workspaces and workspace_id in member_workspaces:
                    return mid  # (b) member of the meeting's bound shared workspace (optional convenience)
                if isinstance(viewers, list) and user_id in viewers:
                    return mid  # (c) redeemed an INDEPENDENT transcript-share link for this meeting
            return None

    async def append_segment(self, meeting_id, segment) -> None:
        # Live segments land in the Redis hash (``meeting:{id}:segments``), flushed to Postgres by
        # the background db-writer (``db_writer.py``) — exactly the parent's
        # persistence-only path (0.10 ``processors.py``): the same pipeline SADDs the meeting into
        # ``active_meetings`` (the db-writer's sweep set) and re-arms the hash TTL, so an abandoned
        # hash cannot linger forever once its segments were flushed.
        if self._redis is None:
            return
        from vexa_meeting_api.outputs.transcripts.db_writer import ACTIVE_MEETINGS_KEY, segments_hash_key

        hash_key = segments_hash_key(meeting_id)
        ttl = settings.integer("REDIS_SEGMENT_TTL", 3600)
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.sadd(ACTIVE_MEETINGS_KEY, str(meeting_id))
            pipe.hset(hash_key, segment["segment_id"], json.dumps(segment))
            pipe.expire(hash_key, ttl)
            await pipe.execute()

    async def changed_after(self, meeting_id, segment_ids, moment) -> "set[str]":
        if not segment_ids:
            return set()
        withdrawn = await self._redis.hgetall(retracted_key(meeting_id)) if self._redis is not None else {}
        withdrawn = {_text(k): _text(v) for k, v in (withdrawn or {}).items()}
        found = changed_after(await self.live_rows(meeting_id), withdrawn, segment_ids, moment)
        from sqlalchemy import select

        from vexa_meeting_api.outputs.transcripts.models import Transcription

        # created_at is when the row was last written, in UTC without a zone.
        async with self._session_factory() as db:
            stored = (await db.execute(select(Transcription.segment_id).where(
                Transcription.meeting_id == int(meeting_id), Transcription.segment_id.in_(segment_ids),
                Transcription.created_at > moment.astimezone(timezone.utc).replace(tzinfo=None),
            ))).scalars().all()
        return found | set(stored)

    async def live_rows(self, meeting_id) -> dict:
        """The live tail (one HGETALL of ``meeting:{id}:segments``), JSON-decoded."""
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        if self._redis is None:
            return {}
        raw = await self._redis.hgetall(segments_hash_key(meeting_id))
        out: dict = {}
        for k, v in (raw or {}).items():
            out[k.decode() if isinstance(k, bytes) else k] = json.loads(v)
        return out

    async def delete_segments(self, meeting_id, segment_ids) -> None:
        # Retraction: withdraw superseded/over-extended pending drafts by segment id. Two legs mirror the
        # append path — HDEL the live hash so an UN-flushed draft never reaches Postgres, and DELETE any
        # rows the db-writer already flushed. Keyed on (meeting_id, segment_id). Idempotent. A step that
        # fails raises, so the withdrawal is taken again. The withdrawal is written first as well, so a flush
        # that stores a copy it read before the delete finds it and deletes that row.
        ids = [str(s) for s in (segment_ids or []) if s]
        if not ids:
            return
        await self._write_withdrawn(meeting_id, ids)
        # Leg 1: drop from the redis flush hash (before the db-writer persists an un-flushed draft).
        if self._redis is not None:
            from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key
            await self._redis.hdel(segments_hash_key(meeting_id), *ids)
        # Leg 2: delete any already-flushed rows.
        from sqlalchemy import bindparam
        from sqlalchemy import text as sql_text

        stmt = sql_text(
            "DELETE FROM transcriptions WHERE meeting_id = :mid AND segment_id IN :sids"
        ).bindparams(bindparam("sids", expanding=True))
        async with self._session_factory() as db:
            await db.execute(stmt, {"mid": int(meeting_id), "sids": ids})
            await db.commit()
        await self._write_withdrawn(meeting_id, ids)

    async def _remember_withdrawn(self, meeting_id, ids) -> None:
        """Keep the ids for readers of ``?since=``. Called only once the deletes are done, so no reader
        drops a segment that a full read still returns."""
        try:
            await self._write_withdrawn(meeting_id, ids)
        except Exception as e:  # noqa: BLE001 — the segments are gone either way
            log.warning("withdrawn segments of meeting %s not remembered: %s", meeting_id, e)

    async def _write_withdrawn(self, meeting_id, ids) -> None:
        """Write when the ids were withdrawn; the last write is the time readers of ``?since=`` go by."""
        if self._redis is not None and ids:
            async with self._redis.pipeline(transaction=True) as pipe:
                pipe.hset(retracted_key(meeting_id), mapping={i: iso(utc_now()) for i in ids})
                pipe.expire(retracted_key(meeting_id), RETRACTED_TTL_SEC)
                await pipe.execute()

    async def upsert_segments(self, meeting_id, segments) -> bool:
        """The db-writer's durable sink — UPSERT a batch of flushed segments into ``transcriptions``
        on the segment identity ``(meeting_id, segment_id)`` (the partial unique index
        ``ix_transcription_meeting_segment`` in the admin-api authoritative schema), exactly the
        parent db-writer's ON CONFLICT statement: idempotent, a re-flushed rewrite lands as an
        UPDATE, never a duplicate row.

        The write holds a key-share lock on the meeting row and reads in the same transaction whether the
        transcript takes no more words. The transcript delete holds that row ``FOR UPDATE`` while it deletes the
        rows and stamps the meeting, so the two never interleave: a write that comes first is deleted with the
        rest, and one that waits finds the stamp and writes nothing. Returns False, and nothing is written, when
        the transcript takes no more words."""
        from sqlalchemy import or_, select

        from vexa_meeting_api.outputs.transcripts.models import Meeting

        rows = segment_upsert_rows(meeting_id, segments)
        if not rows:
            return True
        async with self._session_factory() as db:
            closed = (await db.execute(
                select(or_(Meeting.data.has_key(ARTIFACT_DELETION_FIELD), Meeting.data.has_key(SPEAKERS_ERASED_FIELD)))
                .where(Meeting.id == int(meeting_id)).with_for_update(read=True, key_share=True)
            )).scalars().first()
            if closed:
                await db.rollback()
                self._erased.add(int(meeting_id))
                return False
            await write_segment_rows(db, rows)
            await db.commit()
            return True

    async def settle_finalize_retry(self, meeting_id) -> bool:
        """After the db-writer drained a meeting's hash: a row that carries
        ``transcript_finalize_failed`` (the terminal finalize raised) gets it cleared, its
        ``segments_captured`` recounted from the durable rows, and its ``service_provenance``
        re-derived. The row is locked for the read-modify-write. Returns True when it changed a row;
        a row without the flag is left alone (one PK read), and so is every row where the deployment
        does not report partial outcomes."""
        from vexa_meeting_api.bots.lifecycle.provenance import partial_outcome_enabled, settle_finalize_retry_data

        if not partial_outcome_enabled():
            return False
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return False
        from sqlalchemy import func, select
        from sqlalchemy.orm.attributes import flag_modified

        from vexa_meeting_api.outputs.transcripts.models import Meeting, Transcription

        async with self._session_factory() as db:
            flagged = (await db.execute(select(Meeting.data).where(Meeting.id == mid))).scalars().first()
            if not (isinstance(flagged, dict) and flagged.get("transcript_finalize_failed")):
                return False
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == mid).with_for_update()
            )).scalars().first()
            if meeting is None or meeting.status not in ("completed", "failed"):
                return False
            count = (await db.execute(
                select(func.count()).select_from(Transcription).where(Transcription.meeting_id == mid)
            )).scalar() or 0
            data = settle_finalize_retry_data(
                meeting.status, dict(meeting.data or {}), int(count),
                datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            )
            if data is None:
                return False
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return True
