"""Production adapters — the real implementations of the ``ports.py`` Protocols.

These are the wiring used when the collector runs for real: a SQLAlchemy-async session bound to
the ``meetings`` / ``transcriptions`` tables for the ``TranscriptStore``, and a ``redis.asyncio``
client for the segment-ingestion ``RedisBus`` (XREADGROUP the ``transcription_segments`` stream,
PUBLISH ``tc:meeting:{id}:mutable``).

They are deliberately thin — the carved behavior lives in ``app.py`` / ``ingest.py``; these only
translate the port calls to the concrete clients, exactly as the deployed
``services/meeting-api/meeting_api/collector/`` does (``endpoints.py`` SELECTs; ``consumer.py``
XREADGROUP/XACK; ``processors.py`` HSET/PUBLISH). They carry NO test logic.

Importing the heavy symbols is LAZY (inside ``build_production_app`` / the methods) so the
package can be imported (and unit-tested with the in-memory fakes) without SQLAlchemy-async or
redis installed in the test venv — which is why ``pyproject.toml`` needs NO ``greenlet`` pin
(SQLAlchemy-async is never imported during the gates).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
from datetime import datetime, timezone
from typing import Optional

from . import share_access
from .ports import ARTIFACT_DELETION_FIELD, RedisBus, TranscriptStore, deletion_stamp

log = logging.getLogger("meeting_api.collector.adapters")


def _decode_claimed(resp) -> "list[tuple[str, dict]]":
    """Normalize an XAUTOCLAIM response to ``[(message_id, fields), ...]`` (#636).

    redis-py returns ``[cursor, claimed]`` (older) or ``[cursor, claimed, deleted]`` (Redis 7+),
    where ``claimed`` is ``[(id, {field: value}), ...]``. Ids/keys/values are decoded from bytes so
    the drained fields match ``read_segments``' shape (``ingest`` reads ``fields['payload']``)."""
    if not resp or len(resp) < 2:
        return []
    claimed = resp[1] or []
    out: list[tuple[str, dict]] = []
    for message_id, fields in claimed:
        mid = message_id.decode() if isinstance(message_id, bytes) else message_id
        decoded = {
            (k.decode() if isinstance(k, bytes) else k):
            (v.decode() if isinstance(v, bytes) else v)
            for k, v in (fields or {}).items()
        }
        out.append((mid, decoded))
    return out


def _owned(Meeting, user_id):
    """The SQL of ``share_access.owns``: keyed to ``user_id`` and not a room's meeting."""
    from sqlalchemy import and_

    return and_(Meeting.user_id == user_id, Meeting.data[share_access.ROOM_PRINCIPAL].astext.is_(None))


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _build_share_grant(mode: str, allowed_emails, expires_in_sec: int) -> "tuple[dict, str]":
    """The share-grant record and its one-time secret. ONE definition, because there are now two
    ways to address the meeting it is minted on — the (platform, native) pair and the ROW id — and
    two copies of the hash-at-rest shape would be two places to get the hashing wrong."""
    from datetime import timedelta

    secret = secrets.token_urlsafe(24)
    grant = {
        "id": secrets.token_hex(8),
        "secret_hash": _sha(secret),
        "mode": mode,
        "allowed_emails": list(allowed_emails or []),
        "expires_at": (_now() + timedelta(seconds=int(expires_in_sec))).isoformat(),
        "revoked": False,
        # When it was minted: a person the owner removed is refused by any grant minted BEFORE the
        # removal and admitted by a fresh invite minted after it (share_access.redeem_refusal).
        "created_at": _now().isoformat(),
    }
    return grant, secret


def _iso_utc(dt) -> Optional[str]:
    """UTC ISO-8601 (``…Z``) for a naive-or-aware datetime. The meeting time columns are naive but
    hold UTC (the DB session is UTC); a bare ``isoformat()`` is zone-less, so a browser's ``new Date()``
    parses it as LOCAL and renders it offset by the viewer's UTC offset. Stamping UTC fixes that."""
    if dt is None:
        return None
    aware = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return aware.isoformat().replace("+00:00", "Z")


def _expired(iso: Optional[str]) -> bool:
    """True if the ISO-8601 timestamp is in the past (None = never expires)."""
    if not iso:
        return False
    try:
        exp = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return exp < _now()
    except ValueError:
        return False


def validate_transcript_grant(grant: dict, user_email: Optional[str]) -> Optional[str]:
    """Shared (fake + real) validation of a transcript share grant → an error code, or None if OK.
    open = anyone authenticated; restricted = the caller's verified email ∈ allowed_emails."""
    if grant.get("revoked"):
        return "revoked"
    if _expired(grant.get("expires_at")):
        return "expired"
    if grant.get("mode") == "restricted":
        allowed = {e.lower() for e in grant.get("allowed_emails", [])}
        if not user_email or user_email.lower() not in allowed:
            return "not_allowed"
    return None


def _doc_ref(doc: dict) -> dict:
    """Normalize a connect-doc body to a stored ``data.docs[]`` ref: ``workspace`` + ``path`` are
    required; ``title`` / ``kind`` ride along when present. Doc bodies live in the agent workspace —
    only this ref is persisted."""
    ref = {"workspace": doc.get("workspace"), "path": doc["path"]}
    for k in ("title", "kind"):
        if doc.get(k) is not None:
            ref[k] = doc[k]
    return ref


def _upsert_doc(docs: list[dict], doc: dict) -> list[dict]:
    """Append the doc ref deduped by ``path`` — re-connecting the same path updates in place
    (idempotent, order-preserving)."""
    ref = _doc_ref(doc)
    out = [d for d in docs if d.get("path") != ref["path"]]
    out.append(ref)
    return out


def _remove_doc(docs: list[dict], path: str) -> list[dict]:
    """Drop the doc ref with ``path`` (idempotent when absent)."""
    return [d for d in docs if d.get("path") != path]


# A relative in-meeting offset never approaches this; anything at/above is an absolute epoch.
_EPOCH_THRESHOLD_S = 1_000_000_000  # ~2001-09-09


def _fill_absolute_times(segments: list, base) -> None:
    """Fill each segment's ``absolute_start_time``/``absolute_end_time`` (in place) when a producer
    didn't supply them, so a renderer that keys on absolute time shows the segment.

    ``start``/``end`` carry TWO semantics by producer: a RELATIVE offset into the meeting (the carve —
    small seconds-since-start, bounded by the 4h ceiling) OR an ABSOLUTE epoch-seconds wall-clock (the
    live pipeline — ~1.78e9). Doing ``base + start`` unconditionally treated an absolute epoch as a
    relative offset and added it to ``base`` → year ~2083 (2026 + 56.5 years). Discriminate by
    magnitude: at/above ``_EPOCH_THRESHOLD_S`` the value is already absolute — use it directly; below,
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
        if st >= _EPOCH_THRESHOLD_S:
            s["absolute_start_time"] = _iso_utc(datetime.fromtimestamp(st, timezone.utc))
            s["absolute_end_time"] = _iso_utc(datetime.fromtimestamp(en, timezone.utc))
        elif base is not None:
            s["absolute_start_time"] = _iso_utc(base + timedelta(seconds=st))
            s["absolute_end_time"] = _iso_utc(base + timedelta(seconds=en))


def _segment_to_api(seg: dict) -> dict:
    """Map a stored/Redis segment to an api.v1 ``TranscriptionSegment`` (start/end/text/language
    required; the optional fields ride along)."""
    out = {
        "start": seg.get("start", seg.get("start_time", 0.0)),
        "end": seg.get("end", seg.get("end_time", 0.0)),
        "text": seg.get("text", ""),
        "language": seg.get("language"),
    }
    for k in ("speaker", "speaker_key", "completed", "segment_id", "source", "absolute_start_time", "absolute_end_time", "created_at"):
        if seg.get(k) is not None:
            out[k] = seg[k]
    return out


# The ONE definition of a durable transcript write. Two callers reach it — the db-writer's flush
# of a live meeting's redis hash (``upsert_segments``) and the import route's
# ``complete_transcript_import`` — and a second copy of this statement would be a second place to
# get the segment identity wrong. Keyed on ``(meeting_id, segment_id)`` (the partial unique index
# ``ix_transcription_meeting_segment``): a re-write lands as an UPDATE, never a duplicate row.
_SEGMENT_UPSERT_SQL = """
    INSERT INTO transcriptions (meeting_id, start_time, end_time, text, speaker, language, session_uid, segment_id, source, created_at)
    VALUES (:mid, :start, :end, :text, :speaker, :lang, :uid, :segid, :source, :created)
    ON CONFLICT (meeting_id, segment_id) WHERE segment_id IS NOT NULL
    DO UPDATE SET text = EXCLUDED.text, speaker = EXCLUDED.speaker,
                  start_time = EXCLUDED.start_time, end_time = EXCLUDED.end_time,
                  language = EXCLUDED.language, source = EXCLUDED.source,
                  created_at = EXCLUDED.created_at
"""


def _persisted_segment(row) -> dict:
    """A ``transcriptions`` row → the stored-segment dict ``_segment_to_api`` maps. A durable row is
    confirmed by construction (only completed segments are flushed)."""
    return {
        "start": row.start_time, "end": row.end_time, "text": row.text,
        "language": row.language, "speaker": row.speaker,
        "segment_id": row.segment_id, "completed": True,
        "source": getattr(row, "source", None),
    }


def _segment_upsert_rows(meeting_id, segments) -> "list[dict]":
    """Normalize a batch of segments into the bind-parameter rows ``_SEGMENT_UPSERT_SQL`` takes.
    A segment with no ``segment_id`` is skipped (0.12 ingest guarantees one; a legacy stray is
    skipped, not guessed) and an unparseable start/end likewise. ``source`` is carried, so a chat line
    is still a chat line once it is durable."""
    from datetime import datetime as _dt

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
            "text": seg.get("text") or "", "speaker": seg.get("speaker"),
            "lang": seg.get("language"), "uid": seg.get("session_uid"),
            "segid": str(sid), "source": seg.get("source"), "created": _dt.utcnow(),
        })
    return rows


async def _write_segment_rows(db, rows) -> None:
    """Execute the upsert for every row on an ALREADY-OPEN session, committing nothing. The caller
    owns the transaction — which is how the import writes the segments and completes the row in one."""
    from sqlalchemy import text as sql_text  # lazy: not needed for the in-memory fakes

    stmt = sql_text(_SEGMENT_UPSERT_SQL)
    for row in rows:
        await db.execute(stmt, row)



#: The planned-call keys a room writes on its meeting row (rooms, F1).
ROOM_PLAN_KEYS = ("room", "agenda", "calendar_event_ref", "end_at", "cancelled_at")

class SqlAlchemyTranscriptStore:
    """``TranscriptStore`` over a SQLAlchemy-async ``session_factory`` (the ``meetings`` /
    ``transcriptions`` tables; recordings/notes live in ``meeting.data`` JSONB — NO separate
    table). Carve of ``collector/endpoints.py`` SELECT/merge logic."""

    def __init__(self, session_factory, redis_client=None):
        self._session_factory = session_factory
        # The live Redis hash of in-flight segments (``meeting:{id}:segments``) is merged on read
        # in prod; the merge helper is kept here when a client is provided.
        self._redis = redis_client
        # numeric meeting_id → (native_meeting_id, platform). The id→native map is immutable for a
        # meeting row, so cache it forever once resolved (bounded by the live meeting set).
        self._native_cache: dict[int, tuple[str, str]] = {}
        # Meeting ids whose transcript was deleted. Deletion is one-way, so a positive answer is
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

        from .models import Meeting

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

        from .models import Meeting

        async with self._session_factory() as db:
            data = (await db.execute(select(Meeting.data).where(Meeting.id == mid))).scalars().first()
        erased = isinstance(data, dict) and bool(data.get("artifact_deletion"))
        if erased:
            self._erased.add(mid)
        return erased

    async def erased_meeting_ids(self) -> "list[int]":
        """Every meeting row carrying the deletion stamp, oldest first — the operator sweep's input
        (``erased_feed_sweep``). Served by the ``data`` GIN index."""
        from sqlalchemy import select  # lazy: not needed for the in-memory fakes

        from .models import Meeting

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

        from .models import Meeting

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

    async def _transcript_pg_part(self, db, meeting) -> "tuple[dict, dict, list]":
        """DB-ONLY half: SELECT the persisted ``transcriptions`` for this row and SNAPSHOT every
        meeting-row field the response needs into plain values — all while the session is live.
        Returns ``(snap, seg_by_id, order)``. Nothing here awaits a non-DB backend, so the caller's
        transaction stays scoped to Postgres statements only (#508).

        The row fields are copied to a plain dict on purpose: after the session closes, touching an
        expired ORM attribute raises ``MissingGreenlet`` — the same reason ``bot_spawn/adapters.py``
        snapshots before returning (``:192-194``)."""
        from sqlalchemy import select

        from .models import Transcription

        seg_rows = (
            await db.execute(
                select(Transcription).where(Transcription.meeting_id == meeting.id)
            )
        ).scalars().all()
        data = meeting.data if isinstance(meeting.data, dict) else {}
        # Postgres-persisted segments (the background db-writer flush path).
        seg_by_id: dict = {}
        order: list = []
        for r in seg_rows:
            s = _segment_to_api(_persisted_segment(r))
            sid = s.get("segment_id") or f"pg-{len(order)}"
            if sid not in seg_by_id:
                order.append(sid)
            seg_by_id[sid] = s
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
        self, pg: "tuple[dict, dict, list]", *, viewer_is_owner: bool,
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
        from .projection import project_response_data, visible_recordings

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
                    s = _segment_to_api(seg)
                    sid = s.get("segment_id") or f"rh-{len(order)}"
                    if sid not in seg_by_id:
                        order.append(sid)
                    seg_by_id[sid] = s
            except Exception:
                pass
        segments = sorted((seg_by_id[k] for k in order), key=lambda s: (s.get("start") or 0.0))
        # The dashboard's renderer SKIPS any segment without absolute_start_time
        # (use-vexa-websocket.ts: `if (!seg.absolute_start_time) continue`). Derive it when a producer
        # didn't supply it, so the historical transcript renders. See `_fill_absolute_times`.
        _fill_absolute_times(segments, snap["start_time"] or snap["created_at"])
        return {
            "id": snap["id"],
            "platform": snap["platform"],
            "native_meeting_id": snap["platform_specific_id"],
            "constructed_meeting_url": (data.get("constructed_meeting_url")),
            "status": snap["status"],
            "start_time": _iso_utc(snap["start_time"]),
            "end_time": _iso_utc(snap["end_time"]),
            "recordings": visible_recordings(data, viewer_is_owner=viewer_is_owner),
            "notes": data.get("notes"),
            "data": project_response_data(data, viewer_is_owner=viewer_is_owner),
            "segments": segments,
        }

    async def get_transcript(self, user_id, platform, native_meeting_id) -> Optional[dict]:
        from sqlalchemy import select  # lazy: SQLAlchemy not needed for the in-memory fakes

        from .models import Meeting  # local re-export of the admin-api models

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    _owned(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc())
            )
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = meeting.data if isinstance(meeting.data, dict) else {}
            deletion_state = data.get("artifact_deletion") or {}
            if deletion_state and deletion_state.get("state", "completed") == "completed":
                return None
            pg = await self._transcript_pg_part(db, meeting)
        # Session closed (transaction ended, connection returned to pool) BEFORE the Redis merge (#508).
        # The SELECT above constrains ``Meeting.user_id == user_id``, so a row reached through this
        # path is by construction the caller's own — the native-keyed read has no share branch.
        return await self._merge_live_segments(pg, viewer_is_owner=True)

    async def get_transcript_by_id(self, user_id, meeting_id, member_workspaces=None) -> Optional[dict]:
        """Exact-row transcript for ``meeting.id == meeting_id``, authorized by the SAME three-way rule as
        authorize_subscribe: (a) owner, (b) member of the bound workspace, (c) redeemed a transcript-share
        link (``data.transcript_viewers``). Any other caller → ``None`` (→ 404), so it can never leak an
        unrelated tenant's transcript (P0) while letting a shared recipient load the durable feed."""
        from sqlalchemy import select

        from .models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        async with self._session_factory() as db:
            meeting = (await db.execute(select(Meeting).where(Meeting.id == mid))).scalars().first()
            if not meeting:
                return None
            data = meeting.data if isinstance(meeting.data, dict) else {}
            deletion_state = data.get("artifact_deletion") or {}
            if deletion_state and deletion_state.get("state", "completed") == "completed":
                return None
            is_owner = share_access.owns(meeting.user_id, data, user_id)            # (a) owner
            authorized = (
                is_owner
                or user_id in (data.get("transcript_viewers") or [])                # (c) transcript-share
                or (bool(member_workspaces) and data.get("workspace_id") in member_workspaces)  # (b) bound ws member
            )
            if not authorized:
                return None
            pg = await self._transcript_pg_part(db, meeting)
        # Session closed (transaction ended, connection returned to pool) BEFORE the Redis merge (#508).
        # The response projection reuses branch (a) above — the SAME decision that authorized this
        # read decides which tier of the blob it may carry, so the two can never disagree.
        return await self._merge_live_segments(pg, viewer_is_owner=is_owner)

    async def list_meetings(self, user_id, *, status=None, platform=None, limit=None, offset=None,
                            member_workspaces=None, list_view=False, meeting_id=None, slim=False,
                            metadata_filter=None):
        from sqlalchemy import cast, func, literal, select, text, union_all
        from sqlalchemy.dialects.postgresql import JSONB

        from .models import Meeting
        from .projection import DEFAULT_LIST_LIMIT, LIST_PIN_STATUSES, project_list_data

        async with self._session_factory() as db:
            # ACCESS = owner OR transcript-share viewer OR member of the bound workspace. Shared meetings
            # (owned by someone else) surface in the caller's list so a share recipient can find + open them.
            #
            # #800: the branches are UNIONed, never OR-ed. A single `WHERE a OR b` plans as a backward
            # walk of the created_at index with the OR as a Filter — for a caller with few/old meetings
            # that scans most of the table (100s+ per call under production load). Each branch below is
            # independently index-scannable (owner → ix_meeting_user_event_order /
            # ix_meeting_user_created_at, viewer → ix_meeting_transcript_viewers_gin, workspace →
            # ix_meeting_workspace_event_order / ix_meeting_workspace_created_at — event-order for
            # the list_view sort, created_at for internal enumeration) with its own top-N
            # ORDER BY/LIMIT; the outer query dedups the merged ids and re-orders.
            access = [
                _owned(Meeting, user_id),
                cast(Meeting.data["transcript_viewers"], JSONB).op("@>")(func.to_jsonb(user_id)),
            ]
            if member_workspaces:
                access.append(Meeting.data["workspace_id"].astext.in_(list(member_workspaces)))

            if list_view:
                fetch_bound = (offset or 0) + (limit if limit is not None else DEFAULT_LIST_LIMIT) + 1
            else:
                fetch_bound = ((offset or 0) + limit) if limit else None

            # #1222: the USER-FACING list orders by (non-terminal pin, MEETING EVENT time), not
            # row-creation time — a calendar-managed row is created at import time, so created_at
            # buried the meeting that was live right now under every row created since the import.
            # The expressions are verbatim the ones in ix_meeting_user_event_order /
            # ix_meeting_workspace_event_order (sessions/models.py): the branch top-N must stay an
            # index walk (#800), and the planner only substitutes an expression index when the
            # ORDER BY expression matches it structurally. `meeting_event_time()` is the IMMUTABLE
            # SQL wrapper for COALESCE(data.scheduled_at, start_time, created_at) — created by the
            # admin-api schema sync (MIGRATION-0005). Semantics mirrored by the fake via
            # projection.list_order_key. Internal enumeration (get-by-id filter, /bots/status,
            # calendar sync) keeps created_at DESC — _resolve_owned_native documents "newest owned
            # row" against exactly that order.
            _pin_sql = "status IN ({})".format(
                ", ".join(f"'{s}'" for s in sorted(LIST_PIN_STATUSES)))
            event_order = (
                text(f"({_pin_sql}) DESC"),
                text("meeting_event_time(data, start_time, created_at) DESC"),
                Meeting.id.desc(),
            )

            def _branch(cond):
                s = select(Meeting.id).where(cond)
                if status:
                    # A sequence selects a SET of statuses in SQL (`/bots/status` wants the five
                    # non-terminal ones). Filtering here instead of in Python is the difference
                    # between reading a caller's handful of live meetings and reading their entire
                    # history — see the `slim=` note below (#803).
                    s = s.where(
                        Meeting.status.in_(tuple(status))
                        if isinstance(status, (list, tuple, set, frozenset))
                        else Meeting.status == status
                    )
                if meeting_id is not None:
                    # Detail-by-id: constrain in SQL rather than enumerating the account and
                    # filtering in Python. The access union still decides WHETHER the caller may
                    # see it, so ownership/share semantics are unchanged.
                    s = s.where(Meeting.id == meeting_id)
                if platform:
                    s = s.where(Meeting.platform == platform)
                if metadata_filter:
                    # JSONB containment on the whole `data` blob, nesting the caller's filter under
                    # `metadata` — `data @> '{"metadata": {...}}'`. Written against `data` (not
                    # `data->'metadata'`) deliberately: THAT is the shape `ix_meeting_data_gin`
                    # indexes, so this stays an index scan instead of degrading to a seq scan the
                    # moment an account has history. Filtering in SQL rather than in Python is also
                    # the difference between "the meetings tagged acme-42" and "the tagged ones on
                    # the page you happened to fetch" — the latter is a wrong answer, not a slow one.
                    s = s.where(
                        cast(Meeting.data, JSONB).op("@>")(
                            cast(literal(json.dumps({"metadata": metadata_filter})), JSONB)
                        )
                    )
                if fetch_bound is not None:
                    # ORDER BY inside a compound member is only meaningful (and only kept by
                    # the compiler) together with LIMIT; an unbounded branch returns its full
                    # set, so the outer ORDER BY alone decides. The branch MUST pre-limit by the
                    # SAME key the outer sort uses — a created_at top-N under the event-time sort
                    # would silently drop the very rows the sort exists to surface (#1222).
                    branch_order = event_order if list_view else (Meeting.created_at.desc(),)
                    s = s.order_by(*branch_order).limit(fetch_bound)
                return s

            ids = union_all(*[_branch(c) for c in access]).subquery()
            stmt = (
                select(Meeting)
                .where(Meeting.id.in_(select(ids.c.id)))
                .order_by(*(event_order if list_view else (Meeting.created_at.desc(),)))
            )
            if list_view:
                # #584: the paginated, slim list-view path (GET /bots, GET /meetings). Bound the response
                # with a default page size (an explicit `limit` still wins) and over-fetch one row past
                # the page to compute `has_more` without a second COUNT query.
                effective_limit = limit if limit is not None else DEFAULT_LIST_LIMIT
                if offset:
                    stmt = stmt.offset(offset)
                stmt = stmt.limit(effective_limit + 1)
                rows = (await db.execute(stmt)).scalars().all()
                has_more = len(rows) > effective_limit
                rows = rows[:effective_limit]
            else:
                # Internal enumeration (get-by-id filter, /bots/status, calendar sync): unchanged —
                # explicit `limit` only, NO default cap, full `data` retained below.
                if limit:
                    stmt = stmt.limit(limit)
                if offset:
                    stmt = stmt.offset(offset)
                rows = (await db.execute(stmt)).scalars().all()
                has_more = False

            def _row(m):
                # The ONE ownership decision this row makes. `shared` (the api.v1 field) and the
                # response projection's viewer tier both read it, so a row can never claim to be the
                # caller's while being projected as a stranger's, or the reverse.
                is_owner = share_access.owns(m.user_id, m.data, user_id)
                row = {
                    "id": m.id,
                    "user_id": m.user_id,
                    "platform": m.platform,
                    "native_meeting_id": m.platform_specific_id,
                    "constructed_meeting_url": (m.data or {}).get("constructed_meeting_url")
                    if isinstance(m.data, dict) else None,
                    "status": m.status,
                    "bot_container_id": m.bot_container_id,
                    "start_time": _iso_utc(m.start_time),
                    "end_time": _iso_utc(m.end_time),
                    # api.v1 MeetingResponse declares these at top level; the values live in `data`
                    # (hoisted the same way as `_meeting_projection_from_row` in app.py).
                    "completion_reason": (m.data or {}).get("completion_reason") if isinstance(m.data, dict) else None,
                    "failure_stage": (m.data or {}).get("failure_stage") if isinstance(m.data, dict) else None,
                    "shared": not is_owner,   # surfaced via a share/membership, not owned by the caller
                    "created_at": _iso_utc(m.created_at),
                    "updated_at": _iso_utc(m.updated_at),
                    # #584: the LIST drops the heavy detail keys (speaker_events/bot_logs/recordings/… —
                    # the 4.6 MB / event-loop-wedge cause) but keeps the light metadata it renders
                    # (title/docs/flags).
                    # #803: `slim` extends the SAME projection to a non-list caller that renders none
                    # of the heavy keys either. `/bots/status` powers a running-bots badge, yet it
                    # materialized every byte of `data` — 180 MB for one production account, 144 MB of
                    # it `bot_logs` that no endpoint renders. Four concurrent polls demanded ~740 MB
                    # transiently and OOM-killed the pod. Only callers that genuinely need full `data`
                    # (the detail view, calendar sync, reconciliation) leave both flags off — and
                    # those callers project at their own response edge (app.py) or are internal.
                    #
                    # #1243 follow-up: the projection is VIEWER-AWARE. The owner keeps their own
                    # webhook config here, which is where a 0.10 client reads it back
                    # (`test_10_user_webhook_config_flow`); a share/workspace reader does not.
                    "data": project_list_data(m.data, viewer_is_owner=is_owner) if (list_view or slim)
                    else (m.data if isinstance(m.data, dict) else {}),
                }
                return row

            result = [_row(m) for m in rows]
            return (result, has_more) if list_view else result

    async def authorize_subscribe(self, user_id, platform, native_meeting_id, member_workspaces=None) -> Optional[int]:
        """Authorize a live-transcript subscribe → the meeting ROW id, or None. TWO branches:
        (a) OWNERSHIP (unchanged) — the meeting's owner may always subscribe;
        (b) MEMBERSHIP (Lane A) — any meeting BOUND (``data.workspace_id``) to a shared workspace the
            caller is a member of. ``member_workspaces`` is the caller's workspace-id set (gateway-injected
            x-user-workspaces). The binding IS the authorization: a member of the bound workspace sees the
            feed. Native-id collisions across tenants are handled by scanning candidates and matching the
            binding, never by picking a row blindly."""
        from sqlalchemy import select

        from .models import Meeting

        async with self._session_factory() as db:
            owned = (await db.execute(
                select(Meeting).where(
                    _owned(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(Meeting.created_at.desc()).limit(1)
            )).scalars().first()
            if owned:
                return owned.id  # (a) owner
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
            )).scalars().all()
            for mtg in rows:
                data = mtg.data if isinstance(mtg.data, dict) else {}
                if member_workspaces and data.get("workspace_id") in member_workspaces:
                    return mtg.id  # (b) member of the meeting's bound shared workspace (optional convenience)
                if user_id in (data.get("transcript_viewers") or []):
                    return mtg.id  # (c) redeemed an INDEPENDENT transcript-share link for this meeting
            return None

    async def get_meeting_participants(self, user_id, platform, native_meeting_id) -> Optional[dict]:
        """OWNER-scoped (``ports.TranscriptStore.get_meeting_participants``). ONE session, two reads:
        the newest owned row's ``data['attendees']`` (the calendar invitation's ATTENDEE lines), and
        DISTINCT ``transcriptions.speaker`` for that row ordered by FIRST utterance.

        The speaker read is a grouped aggregate, NOT a segment fetch: a long meeting has thousands of
        rows and this endpoint wants at most a few dozen names, so ``GROUP BY speaker`` keeps the
        response bounded by the cast rather than by the transcript's length (the #584 lesson — never
        let a per-meeting response grow with the meeting)."""
        from sqlalchemy import func, select

        from .models import Meeting, Transcription

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(
                    _owned(Meeting, user_id),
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
            }

    async def bind_workspace(self, user_id, platform, native_meeting_id, workspace_id) -> "Optional[str]":
        """OWNER-scoped: bind the meeting to a shared workspace (``data.workspace_id``) so its members can
        subscribe to the live transcript feed (authorize_subscribe branch b). Many meetings → one workspace
        (Amendment 6). Returns the bound workspace_id, or None if the caller owns no such meeting."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting).where(
                    _owned(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                ).order_by(Meeting.created_at.desc()).limit(1).with_for_update()
            )
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            data["workspace_id"] = workspace_id
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return workspace_id

    async def _mint_share_on(self, stmt, *, mode, allowed_emails, expires_in_sec) -> "Optional[dict]":
        """Mint a grant onto whichever ONE row ``stmt`` selects. The two public mints differ only in
        how they address the meeting; everything after the row is identical."""
        from sqlalchemy.orm.attributes import flag_modified

        async with self._session_factory() as db:
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            grant, secret = _build_share_grant(mode, allowed_emails, expires_in_sec)
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            data["share_grants"] = list(data.get("share_grants", [])) + [grant]
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"id": grant["id"], "token": f"{meeting.id}.{secret}",
                    "mode": mode, "expires_at": grant["expires_at"]}

    async def mint_transcript_share(self, user_id, platform, native_meeting_id, *,
                                    mode="open", allowed_emails=None, expires_in_sec=86400) -> "Optional[dict]":
        """OWNER-scoped: mint an INDEPENDENT transcript share grant (no workspace needed). Stored in
        ``data.share_grants[]`` as {id, secret_hash, mode, allowed_emails, expires_at, revoked} — only the
        HASH, never the token. Returns {id, token, ...} ONCE (token = ``<meeting_id>.<secret>`` so redeem
        resolves the meeting). None if the caller owns no such meeting.

        Addressed by the (platform, native) PAIR, which is not a reliable identity: a row planned from
        an invite whose url no platform matched carries ``platform='unknown'`` and an EMPTY
        ``platform_specific_id``, so no pair addresses it at all (meeting 97, 2026-09-02 — every
        attendee mail for it shipped with no token). Prefer ``mint_transcript_share_by_id``; this one
        stays because 0.10 clients and the ``/transcripts/{platform}/{native}/share`` alias call it."""
        from sqlalchemy import select

        from .models import Meeting

        return await self._mint_share_on(
            select(Meeting).where(
                _owned(Meeting, user_id), Meeting.platform == platform,
                Meeting.platform_specific_id == native_meeting_id,
            ).order_by(Meeting.created_at.desc()).limit(1).with_for_update(),
            mode=mode, allowed_emails=allowed_emails, expires_in_sec=expires_in_sec)

    async def mint_transcript_share_by_id(self, user_id, meeting_id, *,
                                          mode="open", allowed_emails=None, expires_in_sec=86400) -> "Optional[dict]":
        """OWNER-scoped mint addressed by the ROW's primary key — the identity that always exists.

        Same grant, same hash-at-rest, same one-time token shape as the pair-keyed mint above; the
        only difference is the WHERE. Scoped to ``user_id`` so a row the caller does not own is
        indistinguishable from one that does not exist (404 either way) — minting a capability is an
        owner act, and a share route that leaked existence would be worse than one that leaked
        nothing. No ``order_by``: a primary key selects exactly one row or none."""
        from sqlalchemy import select

        from .models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        return await self._mint_share_on(
            select(Meeting).where(
                Meeting.id == mid, _owned(Meeting, user_id),
            ).limit(1).with_for_update(),
            mode=mode, allowed_emails=allowed_emails, expires_in_sec=expires_in_sec)

    async def redeem_transcript_share(self, user_id, user_email, token) -> "Optional[dict]":
        """Redeem a transcript share token (any authenticated user) → grants THIS user subscribe access to
        that meeting's live feed (adds them to ``data.transcript_viewers[]``). Token = ``<meeting_id>.<secret>``.
        Returns {meeting_id, ok} on success, {error} on an invalid/expired/not-allowed grant, or None if the
        token is malformed / the meeting is gone. Cross-user by design — the capability token IS the authz."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        if not token or "." not in token:
            return None
        mid_s, secret = token.split(".", 1)
        try:
            mid = int(mid_s)
        except ValueError:
            return None
        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == mid).with_for_update()
            )).scalars().first()
            if not meeting or not isinstance(meeting.data, dict):
                return None
            data = dict(meeting.data)
            h = _sha(secret)
            grant = next((g for g in data.get("share_grants", []) if g.get("secret_hash") == h), None)
            if not grant:
                return {"error": "invalid"}
            err = validate_transcript_grant(grant, user_email) or share_access.redeem_refusal(
                data, user_id, grant)
            if err:
                return {"error": err}
            share_access.record_redeem(data, user_id, user_email, grant)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return {"meeting_id": mid, "ok": True}

    async def stamp_share_mail(self, user_id, meeting_id, grant_id) -> None:
        """OWNER-scoped: mark that an invite mail was handed over for this grant (`mailed_at`) — what
        the hourly cap counts."""
        await self._owned_row_edit(user_id, meeting_id,
                                   lambda data, m: share_access.stamp_mail(data, str(grant_id)))

    async def count_share_mails_since(self, user_id, since_iso) -> int:
        """Invite mails this owner handed over since ``since_iso``, across all their meetings. One
        indexed scan of the owner's own rows (``ix_meeting_user_created_at``); grants are few."""
        from sqlalchemy import text as sql_text

        async with self._session_factory() as db:
            n = (await db.execute(sql_text(
                "SELECT count(*) FROM meetings m, "
                "jsonb_array_elements(COALESCE(m.data->'share_grants', '[]'::jsonb)) g "
                "WHERE m.user_id = :uid AND (g->>'mailed_at') >= :since"),
                {"uid": int(user_id), "since": str(since_iso)})).scalar()
        return int(n or 0)

    async def backfill_share_roster(self, user_id, meeting_id, emails) -> "Optional[dict]":
        """OWNER-scoped, ONE-TIME per reader: name readers who redeemed before the roster existed
        (``share_access.backfill_roster``), under the row lock, and answer the access view."""
        return await self._owned_row_edit(
            user_id, meeting_id,
            lambda data, m: (share_access.backfill_roster(data, emails, owner_id=m.user_id),
                             share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id))[1])

    async def _owned_row_edit(self, user_id, meeting_id, edit, *, write: bool = True):
        """Run ``edit(data, meeting)`` on the caller's OWN row ``meeting_id`` under its row lock and
        commit. ``None`` when the row is absent or not the caller's — the two are indistinguishable,
        as on every owner-scoped share route. ``edit`` returns the response, or ``None`` for 404."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        async with self._session_factory() as db:
            stmt = select(Meeting).where(Meeting.id == mid, _owned(Meeting, user_id)).limit(1)
            meeting = (await db.execute(stmt.with_for_update() if write else stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            result = edit(data, meeting)
            if result is None or not write:
                return result
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return result

    async def get_share_access(self, user_id, meeting_id) -> "Optional[dict]":
        """OWNER-scoped: who can read this meeting (``share_access.access_view``)."""
        return await self._owned_row_edit(
            user_id, meeting_id,
            lambda data, m: share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id),
            write=False)

    async def revoke_share_grant(self, user_id, meeting_id, grant_id) -> "Optional[dict]":
        """OWNER-scoped: revoke one grant and drop whoever joined through it."""
        def edit(data, m):
            if not share_access.revoke_grant(data, str(grant_id)):
                return None
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)

    async def remove_share_viewer(self, user_id, meeting_id, viewer_id) -> "Optional[dict]":
        """OWNER-scoped: remove one person's access to this meeting."""
        def edit(data, m):
            if not share_access.remove_viewer(data, int(viewer_id)):
                return None
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)

    async def set_share_settings(self, user_id, meeting_id, *, recording: bool) -> "Optional[dict]":
        """OWNER-scoped: whether people this meeting is shared with may play its recording."""
        def edit(data, m):
            share_access.set_settings(data, recording=recording)
            return share_access.access_view(data, meeting_id=m.id, owner_id=m.user_id)
        return await self._owned_row_edit(user_id, meeting_id, edit)

    async def append_segment(self, meeting_id, segment) -> None:
        # Live segments land in the Redis hash (``meeting:{id}:segments``), flushed to Postgres by
        # the background db-writer (``collector/db_writer.py``) — exactly the parent's
        # persistence-only path (0.10 ``processors.py``): the same pipeline SADDs the meeting into
        # ``active_meetings`` (the db-writer's sweep set) and re-arms the hash TTL, so an abandoned
        # hash cannot linger forever once its segments were flushed.
        if self._redis is None:
            return
        from .db_writer import ACTIVE_MEETINGS_KEY, segments_hash_key

        hash_key = segments_hash_key(meeting_id)
        ttl = int(os.environ.get("REDIS_SEGMENT_TTL", "3600"))
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.sadd(ACTIVE_MEETINGS_KEY, str(meeting_id))
            pipe.hset(hash_key, segment["segment_id"], json.dumps(segment))
            pipe.expire(hash_key, ttl)
            await pipe.execute()

    async def delete_segments(self, meeting_id, segment_ids) -> None:
        # Retraction: withdraw superseded/over-extended pending drafts by segment id. Two legs mirror the
        # append path — HDEL the live hash so an UN-flushed draft never reaches Postgres, and DELETE any
        # rows the db-writer already flushed. Keyed on (meeting_id, segment_id). Idempotent.
        ids = [str(s) for s in (segment_ids or []) if s]
        if not ids:
            return
        # Leg 1: drop from the redis flush hash (before the db-writer persists an un-flushed draft).
        if self._redis is not None:
            from .db_writer import segments_hash_key
            try:
                await self._redis.hdel(segments_hash_key(meeting_id), *ids)
            except Exception:  # noqa: BLE001 — best-effort; the DB delete is the durable backstop
                pass
        # Leg 2: delete any already-flushed rows.
        from sqlalchemy import bindparam
        from sqlalchemy import text as sql_text

        stmt = sql_text(
            "DELETE FROM transcriptions WHERE meeting_id = :mid AND segment_id IN :sids"
        ).bindparams(bindparam("sids", expanding=True))
        async with self._session_factory() as db:
            await db.execute(stmt, {"mid": int(meeting_id), "sids": ids})
            await db.commit()

    async def upsert_segments(self, meeting_id, segments) -> None:
        """The db-writer's durable sink — UPSERT a batch of flushed segments into ``transcriptions``
        on the segment identity ``(meeting_id, segment_id)`` (the partial unique index
        ``ix_transcription_meeting_segment`` in the admin-api authoritative schema), exactly the
        parent db-writer's ON CONFLICT statement: idempotent, a re-flushed rewrite lands as an
        UPDATE, never a duplicate row."""
        rows = _segment_upsert_rows(meeting_id, segments)
        if not rows:
            return
        async with self._session_factory() as db:
            await _write_segment_rows(db, rows)
            await db.commit()

    async def complete_transcript_import(self, user_id, meeting_id, *, segments, started_at,
                                        ended_at, source, session_uid) -> "Optional[dict]":
        """Land an imported transcript on the caller's row and COMPLETE it — see
        ``ports.complete_transcript_import`` for the contract.

        ONE transaction, under the same per-user advisory lock ``create_planned_meeting`` and
        ``annotate_meeting`` take, so an import serializes against a concurrent spawn/calendar-sync
        on the same user rather than racing it. Inside it: the row lock, the idempotency check, the
        segment upsert, the status/window write. Either the meeting is completed WITH its words or
        neither happened — a half-import (segments under a `scheduled` row) is exactly the shape
        that made the founder's walk read "MEETING · UPCOMING" over a finished call.

        ``start_time``/``end_time`` are written NAIVE UTC, matching the columns (an aware datetime is
        an asyncpg DataError here — see ``bot_spawn.adapters.update_meeting_status``).
        """
        from sqlalchemy import bindparam, func, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting, Transcription
        from .transcript_import import IN_FLIGHT_STATUSES

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == mid, _owned(Meeting, user_id))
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
                    "start_time": _iso_utc(meeting.start_time),
                    "end_time": _iso_utc(meeting.end_time),
                    "session_uid": session_uid, "source": prior.get("source") or source,
                    "imported_at": prior.get("imported_at"),
                }
            if meeting.status in IN_FLIGHT_STATUSES:
                return {"error": "conflict", "status": meeting.status}

            rows = _segment_upsert_rows(mid, segments)
            await _write_segment_rows(db, rows)

            meeting.status = "completed"
            meeting.start_time = started_at.astimezone(timezone.utc).replace(tzinfo=None)
            meeting.end_time = ended_at.astimezone(timezone.utc).replace(tzinfo=None)
            # The provenance, not a completion_reason. `completion_reason` is a BOT fact — why a run
            # ended — and no bot ran here; writing one would be the double claiming to be a
            # recording. `transcript_import` says what actually happened, and any reader can tell an
            # imported meeting from a captured one by asking for it.
            data["transcript_import"] = {
                "source": source, "session_uid": session_uid, "segments": len(rows),
                "started_at": _iso_utc(meeting.start_time),
                "ended_at": _iso_utc(meeting.end_time),
                "imported_at": _now().isoformat().replace("+00:00", "Z"),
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
                "start_time": _iso_utc(meeting.start_time),
                "end_time": _iso_utc(meeting.end_time),
                "platform": meeting.platform,
                "native_meeting_id": meeting.platform_specific_id,
                "session_uid": session_uid, "source": source,
                "imported_at": data["transcript_import"]["imported_at"],
            }

    async def processed_view_cursor(self, meeting_id, view_id) -> Optional[str]:
        """The ``source_cursor`` of the ``view_id`` view inside ``meeting.data['processed']['views']``
        — the last ``proc:meeting:{id}`` stream entry already durable; the db-writer resumes after it."""
        from sqlalchemy import select

        from .models import Meeting

        async with self._session_factory() as db:
            m = (await db.execute(select(Meeting).where(Meeting.id == int(meeting_id)))).scalars().first()
            if not m or not isinstance(m.data, dict):
                return None
            view = _find_processed_view(m.data, view_id)
            return view.get("source_cursor") if view else None

    async def merge_processed_view(
        self, meeting_id, *, view_id, kind, notes, source_cursor, params=None,
    ) -> None:
        """Persist drained copilot notes into the meeting row's ``data['processed']['views']``
        JSONB (the documented meeting.data home — the same pattern recordings/notes/docs use; NO
        schema change), in the ADDRESSABLE, VERSIONED multi-consumer shape (release DoD):
        the view keyed ``view_id`` is upserted (other views preserved), its ``doc['notes']`` merged
        by note id, ``params`` = the processing metadata APPLIED, ``source_cursor`` = the stream
        position the view reflects. ONE ``SELECT … FOR UPDATE`` row lock."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            stmt = select(Meeting).where(Meeting.id == int(meeting_id)).with_for_update()
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            meeting.data = _upsert_processed_view(
                data, view_id=view_id, kind=kind, notes=notes,
                source_cursor=source_cursor, params=params,
            )
            flag_modified(meeting, "data")
            await db.commit()

    async def _mutate_docs(self, user_id, platform, native_meeting_id, mutator):
        """Owner-scoped atomic read→modify→write of ``meeting.data['docs']`` under ONE
        ``SELECT … FOR UPDATE`` row lock. Returns the updated docs list, or ``None`` when the
        user owns no such meeting."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    _owned(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            docs = mutator(list(data.get("docs", [])))
            data["docs"] = docs
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            return docs

    async def connect_doc(self, user_id, platform, native_meeting_id, doc):
        return await self._mutate_docs(
            user_id, platform, native_meeting_id, lambda docs: _upsert_doc(docs, doc)
        )

    async def disconnect_doc(self, user_id, platform, native_meeting_id, path):
        return await self._mutate_docs(
            user_id, platform, native_meeting_id, lambda docs: _remove_doc(docs, path)
        )

    async def set_intent(self, user_id, platform, native_meeting_id, status, scheduled_at=None):
        """Owner-scoped atomic write of the INTENT status (``idle`` / ``scheduled``) onto the
        ``meetings.status`` column under ONE ``SELECT … FOR UPDATE`` row lock. Stamps / clears
        ``meeting.data['scheduled_at']``. NEVER touches the bot FSM."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            stmt = (
                select(Meeting)
                .where(
                    _owned(Meeting, user_id),
                    Meeting.platform == platform,
                    Meeting.platform_specific_id == native_meeting_id,
                )
                .order_by(Meeting.created_at.desc())
                .limit(1)
                .with_for_update()
            )
            meeting = (await db.execute(stmt)).scalars().first()
            if not meeting:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            prev_status = meeting.status
            prev_at = data.get("scheduled_at")
            new_at = scheduled_at if status == "scheduled" else None
            meeting.status = status
            if status == "scheduled":
                data["scheduled_at"] = new_at
            else:
                data.pop("scheduled_at", None)
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            changed = (prev_status != status) or (prev_at != new_at)
            return {
                "id": meeting.id,
                "user_id": user_id,
                "platform": platform,
                "native_id": native_meeting_id,
                "status": status,
                "scheduled_at": new_at,
                "changed": changed,
            }

    @staticmethod
    def _planned_row(m) -> dict:
        """One meeting ORM row → the ``list_meetings`` dict shape (owner context: shared=False)."""
        return {
            "id": m.id,
            "user_id": m.user_id,
            "platform": m.platform,
            "native_meeting_id": m.platform_specific_id,
            "constructed_meeting_url": (m.data or {}).get("constructed_meeting_url")
            if isinstance(m.data, dict) else None,
            "status": m.status,
            "bot_container_id": m.bot_container_id,
            "start_time": _iso_utc(m.start_time),
            "end_time": _iso_utc(m.end_time),
            "data": m.data if isinstance(m.data, dict) else {},
            "shared": False,
            "created_at": _iso_utc(m.created_at),
            "updated_at": _iso_utc(m.updated_at),
        }

    async def create_planned_meeting(self, user_id, *, platform, native_meeting_id,
                                     title=None, scheduled_at=None, meeting_url=None,
                                     workspace_id=None, auto_join=True, calendar_uid=None,
                                     calendar_source=None,
                                     workspace_source=None, attendees=None,
                                     auto_join_last_attempt=None,
                                     auto_join_error=None, room_plan=None) -> dict:
        """Insert a PLANNED row (intent status, no bot). Takes the SAME per-user advisory lock as
        ``bot_spawn.create_meeting_guarded`` so planned-create serializes with concurrent spawns
        and calendar sync; the unique partial index remains the DB-level backstop (→ duplicate).

        ``auto_join_last_attempt``/``auto_join_error`` seed the row with a backoff already earned
        elsewhere — calendar sync passes them when this row replaces a terminal one the auto-join
        sweep already dispatched for, so the replacement is not due the instant it exists. Written
        in the INSERT, not patched after, so no sweep tick can see the row without them."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.exc import IntegrityError

        from .models import Meeting

        data: dict = {"auto_join": bool(auto_join)}
        if title:
            data["title"] = title
        if scheduled_at:
            data["scheduled_at"] = scheduled_at
        if meeting_url:
            data["constructed_meeting_url"] = meeting_url
        if workspace_id:
            data["workspace_id"] = workspace_id
            if workspace_source:
                data["workspace_source"] = workspace_source
        if calendar_uid:
            data["calendar_uid"] = calendar_uid
        if calendar_source:
            data["calendar_sources"] = [dict(calendar_source)]
            data["calendar_connection_id"] = calendar_source["id"]
            data["calendar_name"] = calendar_source.get("name") or "Calendar"
            data["calendar_managed"] = True
        if attendees:
            data["attendees"] = attendees
        if auto_join_last_attempt:
            data["auto_join_last_attempt"] = auto_join_last_attempt
        if auto_join_error:
            data["auto_join_error"] = auto_join_error
        # A ROOM'S PLANNED CALL (rooms, F1): the room that owns it, its agenda page and the calendar
        # event that is its time's source of truth — data the owner's flows and the room read.
        for key, value in (room_plan or {}).items():
            if key in ROOM_PLAN_KEYS and value:
                data[key] = value
        status = "scheduled" if scheduled_at else "idle"

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            if native_meeting_id is not None:
                dup = (await db.execute(
                    select(Meeting.id).where(
                        Meeting.user_id == user_id,      # the active-row index is per account, room rows too
                        Meeting.platform == platform,
                        Meeting.platform_specific_id == native_meeting_id,
                        Meeting.status.notin_(("completed", "failed")),
                    )
                )).scalars().first()
                if dup is not None:
                    return {"error": "duplicate"}
            m = Meeting(
                user_id=user_id, platform=platform, platform_specific_id=native_meeting_id,
                status=status, data=data,
            )
            db.add(m)
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
                return {"error": "duplicate"}
            await db.refresh(m)
            return self._planned_row(m)

    async def attach_calendar_source(self, user_id, meeting_id, *, calendar_uid,
                                     calendar_sources=None) -> "Optional[dict]":
        """Stamp calendar IDENTITY onto a row in ANY status (the live-row adoption path).

        Deliberately narrower than ``update_planned_meeting``, which refuses an FSM-owned row: an
        imported event whose meeting is already live must attach to THAT row rather than create a
        sibling the auto-join sweep would send a second bot for. Identity keys only — status,
        ``auto_join``, ``auto_join_user_set``, ``calendar_managed`` and ``scheduled_at`` are never
        written here, so adopting a live row can never re-arm or re-dispatch it."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if calendar_uid:
                data["calendar_uid"] = calendar_uid
            if calendar_sources:
                data["calendar_sources"] = [dict(s) for s in calendar_sources]
                primary = calendar_sources[0]
                data["calendar_connection_id"] = primary.get("id")
                data["calendar_name"] = primary.get("name") or "Calendar"
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()
            await db.refresh(meeting)
            return self._planned_row(meeting)

    # The text-search config, used for BOTH the index expression and every query. These MUST be
    # the same string: an index on to_tsvector('english', text) is invisible to a query that says
    # to_tsvector('simple', text), and the failure is silent — correct answers, seq scan, no error.
    FTS_CONFIG = "english"
    # Bound on each lock wait of the concurrent FTS index build (ensure_fts_index).
    FTS_INDEX_LOCK_TIMEOUT_MS = 5000

    async def search_transcripts(self, user_id, query, *, limit=20, offset=0,
                                 platform=None, native_meeting_id=None,
                                 meeting_db_id=None) -> list[dict]:
        """Owner-scoped FTS over transcript segments (see ports.search_transcripts).

        Measured on 210k segments across two tenants (dogfood, 2026-08-29): a rare term took
        914ms unindexed for a 400-meeting tenant and 0.108ms with the GIN index — and 45.7ms →
        0.126ms even for a 24-meeting one, because the dominant cost is computing to_tsvector()
        per row at query time, not finding the rows. The index is part of the feature, not a
        later optimisation.
        """
        from sqlalchemy import text as sql_text

        q = (query or "").strip()
        if not q:
            return []

        cfg = self.FTS_CONFIG
        sql = sql_text(f"""
            SELECT t.id                AS segment_row_id,
                   -- `meeting_db_id`, never `meeting_id`: the INT row id must not travel
                   -- under the name that means the platform's STRING id on every other
                   -- tool. Emitting it as `meeting_id` is the regression this branch's
                   -- identity gate exists to stop.
                   t.meeting_id        AS meeting_db_id,
                   m.platform          AS platform,
                   m.platform_specific_id AS native_meeting_id,
                   t.start_time        AS start,
                   t.end_time          AS "end",
                   t.speaker           AS speaker,
                   t.language          AS language,
                   ts_rank_cd(to_tsvector('{cfg}', t.text), qq) AS rank,
                   ts_headline('{cfg}', t.text, qq,
                       'StartSel=<mark>,StopSel=</mark>,MaxWords=24,MinWords=8,MaxFragments=2') AS snippet,
                   t.text              AS text
            FROM transcriptions t
            JOIN meetings m ON m.id = t.meeting_id,
                 websearch_to_tsquery('{cfg}', :q) AS qq
            WHERE m.user_id = :uid AND m.data->>'room_principal' IS NULL
              AND to_tsvector('{cfg}', t.text) @@ qq
              -- Explicit casts: asyncpg cannot infer a bind parameter's type when it appears
              -- only in `IS NULL` ("could not determine data type of parameter $3"), so an
              -- optional filter must state its own type.
              AND (CAST(:platform AS text) IS NULL OR m.platform = CAST(:platform AS text))
              -- The EXACT row wins over the room code: a Google Meet code names a ROOM and
              -- every session ever held on that link answers to it, so a caller who supplied
              -- both is asking about one meeting. Same explicit-cast rule as the filters above.
              AND (CAST(:mid AS bigint) IS NULL OR t.meeting_id = CAST(:mid AS bigint))
              AND (CAST(:mid AS bigint) IS NOT NULL
                   OR CAST(:native AS text) IS NULL
                   OR m.platform_specific_id = CAST(:native AS text))
            ORDER BY rank DESC, t.meeting_id DESC, t.start_time ASC
            LIMIT :lim OFFSET :off
        """)
        async with self._session_factory() as db:
            rows = (await db.execute(sql, {
                "q": q, "uid": user_id, "platform": platform, "native": native_meeting_id,
                "mid": meeting_db_id,
                "lim": max(1, min(int(limit or 20), 100)), "off": max(0, int(offset or 0)),
            })).mappings().all()
        return [dict(r) for r in rows]

    async def ensure_fts_index(self) -> dict:
        """Build the transcript FTS index CONCURRENTLY, idempotently, out of band.

        Deliberately NOT part of ``_sync_indexes``: that wraps each index in a SAVEPOINT, and
        ``CREATE INDEX CONCURRENTLY`` cannot run inside a transaction block. It also must not run
        in-band at boot — a plain CREATE INDEX takes ACCESS EXCLUSIVE on ``transcriptions``, the
        highest-row-count table, which would stall startup for as long as the build takes.

        Safe to call on every boot BECAUSE SEARCH WORKS WITHOUT IT: a missing or half-built index
        means a slower query, never a wrong answer and never a failed request. That is what keeps
        this off the deploy's critical path — unlike ``meeting_event_time`` (MIGRATION-0005),
        whose absence makes every list request fail.

        Handles the one real trap: a failed CONCURRENTLY build leaves an INVALID index behind that
        Postgres silently never uses. We detect it via ``pg_index.indisvalid``, drop it, and rebuild.

        Every wait is bounded by ``FTS_INDEX_LOCK_TIMEOUT_MS``: the build first waits for each
        transaction already open, and a long-open one fails the build in seconds instead of holding
        SHARE UPDATE EXCLUSIVE on ``transcriptions`` (which queues every DDL on the table) for as
        long as it stays open. A failed build tries to drop its own INVALID leftover (the drop waits
        on the same transactions, so it may fail too) and returns ``{"status": "failed"}``; the
        next boot drops whatever is left and builds again.
        """
        from sqlalchemy import text as sql_text
        from sqlalchemy.exc import DBAPIError

        name = "ix_transcription_text_fts"
        # AUTOCOMMIT: CREATE/DROP INDEX CONCURRENTLY cannot run in a transaction block.
        engine = self._session_factory.kw["bind"] if hasattr(self._session_factory, "kw") else None
        engine = engine or getattr(self, "_engine", None)
        if engine is None:
            return {"status": "skipped", "reason": "no engine handle"}

        valid_sql = sql_text(
            "SELECT i.indisvalid FROM pg_class c JOIN pg_index i ON i.indexrelid = c.oid "
            "WHERE c.relname = :n")
        drop_sql = sql_text(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
        create_sql = (f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON transcriptions "
                      f"USING gin (to_tsvector('{self.FTS_CONFIG}', text))")
        async with engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            state = (await conn.execute(valid_sql, {"n": name})).scalar()
            if state is True:
                return {"status": "present", "index": name}
            await conn.execute(sql_text(f"SET lock_timeout = '{int(self.FTS_INDEX_LOCK_TIMEOUT_MS)}ms'"))
            try:
                if state is False:
                    # A previous CONCURRENTLY build failed. The leftover is INVALID and unusable —
                    # Postgres will not error on it, it will simply never use it. Drop and rebuild.
                    await conn.execute(drop_sql)
                await conn.execute(sql_text(create_sql))
                return {"status": "created", "index": name}
            except DBAPIError as e:
                reason = str(getattr(e, "orig", e)).strip().splitlines()[0]
                try:
                    if (await conn.execute(valid_sql, {"n": name})).scalar() is False:
                        await conn.execute(drop_sql)
                except DBAPIError:
                    pass
                return {"status": "failed", "index": name, "reason": reason,
                        "by_hand": f"DROP INDEX CONCURRENTLY IF EXISTS {name}; {create_sql}"}
            finally:
                await conn.execute(sql_text("RESET lock_timeout"))

    async def annotate_meeting(self, user_id, meeting_id, *, title=None,
                               metadata=None, notes=None) -> "Optional[dict]":
        """Caller-owned annotations on a row in ANY status (see ports.annotate_meeting).

        Modelled on ``attach_calendar_source``, not on ``update_planned_meeting``: nothing written
        here is read by the dispatch pipeline, so there is no FSM to fight and no status check."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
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
                from .projection import check_metadata_bounds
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
                meeting.data = data
                flag_modified(meeting, "data")

            await db.commit()
            await db.refresh(meeting)
            return self._planned_row(meeting)

    async def update_planned_meeting(self, user_id, meeting_id, updates) -> "Optional[dict]":
        """ROW-id-addressed PATCH of a planned row (intent status only). ``updates`` carries only
        the keys the caller sent — presence means apply (None clears where documented)."""
        from sqlalchemy import bindparam, select, text
        from sqlalchemy.exc import IntegrityError
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            await db.execute(
                text("SELECT pg_advisory_xact_lock(:uid)").bindparams(bindparam("uid", user_id))
            )
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("idle", "scheduled"):
                return {"error": "conflict"}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}

            if "native_meeting_id" in updates:
                new_platform = updates.get("platform") or meeting.platform
                new_native = updates["native_meeting_id"]
                if new_native is not None:
                    dup = (await db.execute(
                        select(Meeting.id).where(
                            _owned(Meeting, user_id),
                            Meeting.platform == new_platform,
                            Meeting.platform_specific_id == new_native,
                            Meeting.status.notin_(("completed", "failed")),
                            Meeting.id != meeting_id,
                        )
                    )).scalars().first()
                    if dup is not None:
                        return {"error": "duplicate"}
                meeting.platform = new_platform
                meeting.platform_specific_id = new_native
            if "constructed_meeting_url" in updates:
                if updates["constructed_meeting_url"]:
                    data["constructed_meeting_url"] = updates["constructed_meeting_url"]
                else:
                    data.pop("constructed_meeting_url", None)
            if "title" in updates:
                if updates["title"]:
                    data["title"] = updates["title"]
                else:
                    data.pop("title", None)
            if "scheduled_at" in updates:
                if updates["scheduled_at"]:
                    data["scheduled_at"] = updates["scheduled_at"]
                    meeting.status = "scheduled"
                else:
                    data.pop("scheduled_at", None)
                    meeting.status = "idle"
            if "workspace_id" in updates:
                if updates["workspace_id"]:
                    # an explicit bind is the USER's choice — it also lifts any series tombstone
                    data["workspace_id"] = updates["workspace_id"]
                    data["workspace_source"] = "user"
                    data.pop("workspace_unbound", None)
                else:
                    # explicit unbind tombstones the series row so sync never re-inherits it
                    data.pop("workspace_id", None)
                    data.pop("workspace_source", None)
                    if (data.get("calendar_uid")):
                        data["workspace_unbound"] = True
            if "attendees" in updates:
                if updates["attendees"]:
                    data["attendees"] = updates["attendees"]
                else:
                    data.pop("attendees", None)
            for key in ROOM_PLAN_KEYS:
                if key in updates:
                    if updates[key]:
                        data[key] = updates[key]
                    else:
                        data.pop(key, None)
            if "auto_join" in updates:
                data["auto_join"] = bool(updates["auto_join"])
            # The USER's own auto-join choice, marked so calendar sync stops deriving the flag
            # from the connected calendars' policy for this row.
            if "auto_join_user_set" in updates:
                if updates["auto_join_user_set"]:
                    data["auto_join_user_set"] = True
                else:
                    data.pop("auto_join_user_set", None)
            if "calendar_uid" in updates:
                if updates["calendar_uid"]:
                    data["calendar_uid"] = updates["calendar_uid"]
                else:
                    data.pop("calendar_uid", None)
            if "calendar_sources" in updates:
                if updates["calendar_sources"]:
                    data["calendar_sources"] = updates["calendar_sources"]
                else:
                    data.pop("calendar_sources", None)
            for key in ("calendar_connection_id", "calendar_name"):
                if key in updates:
                    if updates[key]:
                        data[key] = updates[key]
                    else:
                        data.pop(key, None)
            if "calendar_managed" in updates:
                data["calendar_managed"] = bool(updates["calendar_managed"])

            meeting.data = data
            flag_modified(meeting, "data")
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
                return {"error": "duplicate"}
            await db.refresh(meeting)
            return self._planned_row(meeting)

    async def delete_planned_meeting(self, user_id, meeting_id) -> "Optional[bool]":
        from sqlalchemy import select

        from .models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("idle", "scheduled"):
                return False
            await db.delete(meeting)
            await db.commit()
            return True

    async def prepare_completed_artifact_deletion(self, user_id, meeting_id) -> "Optional[dict]":
        from datetime import datetime, timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("completed", "failed"):
                return {"error": "conflict"}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            prior = data.get("artifact_deletion") or {}
            already_deleted = bool(
                prior and prior.get("state", "completed") == "completed"
            )
            if not already_deleted:
                data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
                    "pending", prior=prior,
                    at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
            return {
                "meeting_id": meeting.id,
                "recordings": list(data.get("recordings") or []),
                "already_deleted": already_deleted,
            }

    async def mark_delete_when_ended(self, user_id, meeting_id) -> "Optional[dict]":
        from datetime import datetime, timezone

        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting
        from .ports import DELETE_WHEN_ENDED_FIELD

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status in ("completed", "failed"):
                return {"terminal": True}
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            if not data.get(DELETE_WHEN_ENDED_FIELD):
                data[DELETE_WHEN_ENDED_FIELD] = {
                    "requested_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
                meeting.data = data
                flag_modified(meeting, "data")
                await db.commit()
            return {"platform": meeting.platform, "native_meeting_id": meeting.platform_specific_id}

    async def delete_when_ended_requested(self, user_id, meeting_id) -> bool:
        from sqlalchemy import select

        from .models import Meeting
        from .ports import DELETE_WHEN_ENDED_FIELD

        async with self._session_factory() as db:
            data = (await db.execute(
                select(Meeting.data).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
            )).scalars().first()
            return bool(isinstance(data, dict) and data.get(DELETE_WHEN_ENDED_FIELD))

    async def finalize_completed_artifact_deletion(self, user_id, meeting_id) -> "Optional[bool]":
        from datetime import datetime, timezone

        from sqlalchemy import delete, select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting, Transcription

        async with self._session_factory() as db:
            meeting = (await db.execute(
                select(Meeting).where(Meeting.id == meeting_id, _owned(Meeting, user_id))
                .with_for_update()
            )).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ("completed", "failed"):
                return False
            await db.execute(delete(Transcription).where(Transcription.meeting_id == meeting_id))
            data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
            for key in ("recordings", "processed", "notes", "share_grants", "transcript_viewers"):
                data.pop(key, None)
            data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
                "completed", at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
            meeting.data = data
            flag_modified(meeting, "data")
            await db.commit()

        # The DB tombstone makes this retryable: if Redis cleanup fails, a repeat reaches this same
        # terminal row and tries the cache/stream cleanup again without resurrecting durable data.
        if self._redis is not None:
            from .ports import erased_meeting_cache_keys

            await self._redis.delete(*erased_meeting_cache_keys(meeting_id))
            await self._redis.srem("active_meetings", str(meeting_id))
        return True

    # ── account erase (P15): every row keyed to one person, HARD-deleted — no tombstone ─────────
    async def account_meetings(self, user_id) -> "list[dict]":
        """Every meeting row keyed to ``user_id``, each with ``room`` (a room's row, which an account
        erase leaves) and its recordings. Reads only the columns and JSONB paths it needs: the erase
        polls this while it waits for a bot to leave."""
        from sqlalchemy import select

        from .models import Meeting

        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting.id, Meeting.status, Meeting.platform, Meeting.platform_specific_id,
                       Meeting.data["recordings"].label("recordings"),
                       Meeting.data["room_principal"].label("room"))
                .where(Meeting.user_id == int(user_id)).order_by(Meeting.id)
            )).all()
        return [{"id": int(r.id), "status": r.status, "platform": r.platform,
                 "native_meeting_id": r.platform_specific_id,
                 "recordings": list(r.recordings) if isinstance(r.recordings, list) else [],
                 "room": bool(r.room)} for r in rows]

    async def erase_account_meeting(self, user_id, meeting_id) -> "Optional[dict]":
        """Hard-delete one of the person's meetings: its Redis keys, then transcripts, sessions and
        the row, in one transaction. ``None`` when the row is gone (a retry); ``{"error":
        "conflict"}`` when a bot owns it again. The caller has deleted its objects already."""
        from sqlalchemy import delete, select

        from ..sessions.models import MeetingSession
        from .models import Meeting, Transcription
        from .ports import ACCOUNT_ERASABLE_STATUSES, erased_meeting_cache_keys

        mid = int(meeting_id)
        owned = (Meeting.id == mid, _owned(Meeting, user_id))
        async with self._session_factory() as db:
            status = (await db.execute(select(Meeting.status).where(*owned))).scalars().first()
        if status is None:
            return None
        if status not in ACCOUNT_ERASABLE_STATUSES:
            return {"error": "conflict", "status": status}
        # Redis BEFORE the row, and outside the transaction (no session held across a non-DB await):
        # a failure here leaves the row, so a retry finds it and tries again.
        if self._redis is not None:
            await self._redis.delete(*erased_meeting_cache_keys(mid))
            await self._redis.srem("active_meetings", str(mid))
        async with self._session_factory() as db:
            meeting = (await db.execute(select(Meeting).where(*owned).with_for_update())).scalars().first()
            if meeting is None:
                return None
            if meeting.status not in ACCOUNT_ERASABLE_STATUSES:
                return {"error": "conflict", "status": meeting.status}
            transcripts = (await db.execute(
                delete(Transcription).where(Transcription.meeting_id == mid))).rowcount or 0
            sessions = (await db.execute(
                delete(MeetingSession).where(MeetingSession.meeting_id == mid))).rowcount or 0
            await db.execute(delete(Meeting).where(Meeting.id == mid))
            await db.commit()
        self._native_cache.pop(mid, None)
        self._erased.discard(mid)
        return {"transcripts": int(transcripts), "sessions": int(sessions)}

    async def erase_account_cache(self, user_id, meeting_ids=()) -> dict:
        """Delete the person's own Redis keys (``ports.account_cache_keys``) and the queued webhook
        deliveries of ``meeting_ids``; the counts removed."""
        if self._redis is None:
            return {"cache_keys": 0, "webhook_deliveries": 0}
        from ..webhooks.retry import purge_labels
        from .ports import account_cache_keys, account_cache_patterns

        keys = list(account_cache_keys(user_id))
        for pattern in account_cache_patterns(user_id):
            async for key in self._redis.scan_iter(match=pattern):
                keys.append(key)
        deliveries = await purge_labels(self._redis, {f"meeting:{int(m)}" for m in meeting_ids})
        return {"cache_keys": int(await self._redis.delete(*keys) or 0), "webhook_deliveries": deliveries}

    async def scrub_room_rows(self, user_id) -> int:
        """Remove the payer's own settings (``ports.ROOM_ROW_PAYER_KEYS``) from every room's row
        keyed to ``user_id``; the room keeps its meeting. The number of rows changed."""
        from sqlalchemy import select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting
        from .ports import ROOM_ROW_PAYER_KEYS

        changed = 0
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(Meeting.user_id == int(user_id),
                                      Meeting.data[share_access.ROOM_PRINCIPAL].astext.is_not(None))
                .order_by(Meeting.id).with_for_update()
            )).scalars().all()
            for meeting in rows:
                data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
                if any(key in data for key in ROOM_ROW_PAYER_KEYS):
                    for key in ROOM_ROW_PAYER_KEYS:
                        data.pop(key, None)
                    meeting.data = data
                    flag_modified(meeting, "data")
                    changed += 1
            await db.commit()
        return changed

    async def forget_reader(self, user_id) -> int:
        """Take the person out of every OTHER person's meeting they were a reader of
        (``share_access.forget_reader``); the number of meetings changed."""
        from sqlalchemy import or_, select
        from sqlalchemy.orm.attributes import flag_modified

        from .models import Meeting

        uid = int(user_id)
        changed = 0
        async with self._session_factory() as db:
            rows = (await db.execute(
                select(Meeting).where(
                    Meeting.user_id != uid,
                    or_(Meeting.data["transcript_viewers"].contains([uid]),
                        Meeting.data["share_viewers"].contains([{"user_id": uid}]),
                        Meeting.data["share_removed"].contains([{"user_id": uid}])))
                .order_by(Meeting.id).with_for_update()
            )).scalars().all()
            for meeting in rows:
                data = dict(meeting.data) if isinstance(meeting.data, dict) else {}
                if share_access.forget_reader(data, uid):
                    meeting.data = data
                    flag_modified(meeting, "data")
                    changed += 1
            await db.commit()
        return changed


class RedisStreamBus:
    """``RedisBus`` over a ``redis.asyncio`` client — XREADGROUP the segments stream, XACK,
    PUBLISH ``tc:meeting:{id}:mutable``. Carve of ``collector/consumer.py`` + ``processors.py``."""

    def __init__(self, client):
        self._client = client
        self._reclaim_unsupported = False  # #636: log-once latch when the Redis lacks XAUTOCLAIM
        self._prune_unsupported = False  # #660: log-once latch when the Redis lacks XINFO CONSUMERS

    async def read_segments(self, *, group, consumer, stream, count=10):
        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass  # BUSYGROUP — group already exists
        resp = await self._client.xreadgroup(
            groupname=group, consumername=consumer, streams={stream: ">"}, count=count
        )
        out: list[tuple[str, dict]] = []
        for _stream_name, messages in resp or []:
            for message_id, fields in messages:
                mid = message_id.decode() if isinstance(message_id, bytes) else message_id
                decoded = {
                    (k.decode() if isinstance(k, bytes) else k):
                    (v.decode() if isinstance(v, bytes) else v)
                    for k, v in fields.items()
                }
                out.append((mid, decoded))
        return out

    async def reclaim_orphans(self, *, group, stream, consumer, min_idle_ms, count=10):
        """#636: XAUTOCLAIM idle (crashed-replica) entries from the group's PEL into ``consumer``.
        Bounded (single call, ``count`` cap) — the returned cursor lets the next tick continue.

        XAUTOCLAIM needs **Redis >= 6.2**. On an older server (e.g. Redis 6.0, which the Lite image
        bundled — the #636 regression the v0.12.5 witness caught) the command is unknown; rather than
        crash the segment-consumer loop every tick, degrade to a **no-op** (return no reclaimed
        entries). The normal consume path (XREADGROUP) is unaffected; only cross-replica orphan
        recovery is unavailable until Redis is upgraded. Logged once."""
        from redis.exceptions import ResponseError

        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass  # BUSYGROUP — group already exists
        try:
            resp = await self._client.xautoclaim(
                name=stream, groupname=group, consumername=consumer,
                min_idle_time=min_idle_ms, start_id="0-0", count=count,
            )
        except ResponseError as e:
            msg = str(e).lower()
            if "unknown command" in msg or "xautoclaim" in msg:
                if not self._reclaim_unsupported:
                    self._reclaim_unsupported = True
                    log.warning(
                        "XAUTOCLAIM unsupported on this Redis (needs >= 6.2) — #636 orphan reclaim "
                        "disabled; normal segment consumption is unaffected. Upgrade Redis to re-enable."
                    )
                return []
            raise
        return _decode_claimed(resp)

    async def list_consumers(self, *, group, stream):
        """#660: XINFO CONSUMERS → ``[{"name", "pending", "idle"}, ...]`` (idle in ms), the seam the
        reclaim sweep uses to find abandoned per-recreate ghost consumers.

        Degrades to ``[]`` on a Redis that rejects the command (NOGROUP before the group exists, or an
        ``unknown command`` on a server without XINFO CONSUMERS) — the SAME no-op-on-unsupported
        contract ``reclaim_orphans`` uses for XAUTOCLAIM, so consumer-pruning being unavailable never
        breaks the normal XREADGROUP consume path. Logged once."""
        from redis.exceptions import ResponseError

        try:
            resp = await self._client.xinfo_consumers(stream, group)
        except ResponseError as e:
            msg = str(e).lower()
            if "unknown command" in msg or "xinfo" in msg:
                if not self._prune_unsupported:
                    self._prune_unsupported = True
                    log.warning(
                        "XINFO CONSUMERS unsupported on this Redis — #660 ghost-consumer prune "
                        "disabled; normal segment consumption is unaffected. Upgrade Redis to re-enable."
                    )
                return []
            if "nogroup" in msg:
                return []  # group not created yet — nothing to prune
            raise
        out: list[dict] = []
        for entry in resp or []:
            info = {
                (k.decode() if isinstance(k, bytes) else k): v
                for k, v in entry.items()
            }
            name = info.get("name")
            out.append({
                "name": name.decode() if isinstance(name, bytes) else name,
                "pending": int(info.get("pending") or 0),
                "idle": int(info.get("idle") or 0),
            })
        return out

    async def delete_consumer(self, *, group, stream, consumer):
        """#660: XGROUP DELCONSUMER — returns the pending count the consumer held (0 for a ghost)."""
        return await self._client.xgroup_delconsumer(stream, group, consumer)

    async def ack(self, *, group, stream, message_ids):
        if message_ids:
            await self._client.xack(stream, group, *message_ids)

    async def publish(self, channel, data):
        return await self._client.publish(channel, data)

    async def xadd(self, stream, payload):
        """Append one entry to a redis STREAM under the ``payload`` field — the native transcript feed
        ``tc:meeting:{native}`` the collector owns as single writer (P23)."""
        return await self._client.xadd(stream, {"payload": json.dumps(payload)})

    async def settle_chat_send(self, request_id, *, meeting_id, posted, reason=None):
        """``RedisBus.settle_chat_send`` over the same Redis the chat-send route records in."""
        from ..chat_delivery import ChatDeliveryLedger

        return await ChatDeliveryLedger(self._client).settle(
            request_id, meeting_id=meeting_id, posted=posted, reason=reason)


def build_production_app(
    *,
    database_url: Optional[str] = None,
    redis_url: Optional[str] = None,
):
    """Construct the collector app with real SQLAlchemy-async + redis adapters from env.

    Lazy-imports SQLAlchemy + redis so the package can be imported (and unit-tested with fakes)
    without those runtime deps installed in the gate venv.
    """
    import redis.asyncio as aioredis
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from ..db import build_engine
    from .app import create_app

    database_url = database_url or os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/vexa"
    )
    redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")

    engine = build_engine(database_url)  # #635: env-steered pool
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    # #528: hardened Redis client (see meeting_api/__main__.py) — bounded timeouts + keepalive +
    # health checks so a Redis blip self-heals within socket_timeout instead of hanging the consumer.
    redis_client = aioredis.from_url(
        redis_url, decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )

    store = SqlAlchemyTranscriptStore(session_factory, redis_client=redis_client)
    bus = RedisStreamBus(redis_client)
    return create_app(store, bus)
