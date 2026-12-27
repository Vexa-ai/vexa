"""In-process fakes satisfying the collector's ports — for the ingestion eval AND the gateway
conformance harness (both drive the SAME shipped ``create_app`` / ``ingest`` with these).

  * ``InMemoryTranscriptStore`` — a dict-backed ``TranscriptStore``. ``seed_meeting`` plants a
    meeting (mirrors a ``meetings`` row + its ``data`` JSONB); ``append_segment`` accumulates
    segments by ``segment_id`` (last-write-wins, the parent's Redis-hash identity). ``get_transcript``
    emits an api.v1 ``TranscriptionResponse``-shaped dict; ``list_meetings`` emits
    ``MeetingResponse``-shaped dicts.
  * ``FakeRedisBus`` — a fakeredis-backed ``RedisBus`` wrapper: ``xadd`` to enqueue a stream
    message, ``read_segments`` drains via XREADGROUP, ``publish`` records (and forwards to
    fakeredis pubsub) the ``:mutable`` updates so a test can assert the gateway-facing payload.

These carry NO production logic — they only stand in for Postgres + Redis so the eval/conformance
run OFFLINE (no docker), exactly like the gateway lane's port-fakes.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.meeting.record.fakes import InMemoryMeetings
from vexa_meeting_api.meeting.retention.fakes import InMemoryRetention
from vexa_meeting_api.meeting.sharing import access_list as share_access
from vexa_meeting_api.meeting.sharing.fakes import InMemoryShares
from vexa_meeting_api.meeting.tables.statuses import BOT_RUNNING_STATUSES
from vexa_meeting_api.outputs.transcripts.cursor import changed_after, changed_since, iso
from vexa_meeting_api.outputs.transcripts.ports import SPEAKERS_ERASED_FIELD, takes_no_more_words
from vexa_meeting_api.outputs.transcripts.segment_time import in_time_order


def _segment_to_api(seg: dict) -> dict:
    """A stored segment → api.v1 ``TranscriptionSegment`` (start/end/text/language required)."""
    out = {
        "start": float(seg.get("start", 0.0)),
        "end": float(seg.get("end", 0.0)),
        "text": seg.get("text", ""),
        "language": seg.get("language"),
    }
    for k in ("speaker", "speaker_key", "speaker_from", "completed", "segment_id", "source", "absolute_start_time",
              "absolute_end_time"):
        if seg.get(k) is not None:
            out[k] = seg[k]
    return out


class InMemoryTranscriptStore(InMemoryShares, InMemoryMeetings, InMemoryRetention):
    """A dict-backed ``TranscriptStore``. Owner-scoped by ``user_id`` (the authorization
    boundary). Keyed internally by the synthetic ``meeting_id``.

    Pass ``redis_client`` (fakeredis) to mirror the PRODUCTION topology exactly: ``append_segment``
    then lands live segments in the redis hash ``meeting:{id}:segments`` (+ ``active_meetings``),
    ``get_transcript`` merges the durable dict with that hash, and the db-writer tick
    (``db_writer.db_writer_tick``) moves segments from the hash into the durable dict via
    ``upsert_segments`` — so the flush/trim/read-merge seam is testable offline, no docker."""

    def __init__(self, redis_client=None):
        # meeting_id -> {user_id, platform, native_meeting_id, status, start_time, end_time,
        #                data, segments: {segment_id: seg}}
        self._meetings: dict[int, dict] = {}
        self._next_id = 1
        self._holds: list[dict] = []
        self._ages: dict[tuple[str, str], int] = {}
        # {meeting_id: {segment_id: when}}: the withdrawn segments ``?since=`` reports.
        self._retracted: dict[int, dict[str, str]] = {}
        # Optional live-segment redis (fakeredis in tests) — mirrors the prod adapter's split
        # between the in-flight hash (redis) and the durable rows (the dict standing in for PG).
        self._redis = redis_client
        self._to_silence: set[int] = set()
        self._refused_in: set[int] = set()
        # {key: date}: what ``deleted_plans`` notes in Redis.
        self._deleted_plans: dict[str, str] = {}

    async def get_transcript_gaps(self, meeting_id) -> list:
        """Mirror of the real store: the stored ``transcript_gaps`` report of a row, ``[]`` when none."""
        try:
            m = self._meetings.get(int(meeting_id))
        except (TypeError, ValueError):
            return []
        gaps = ((m or {}).get("data") or {}).get("transcript_gaps")
        return list(gaps) if isinstance(gaps, list) else []

    async def transcript_erased(self, meeting_id) -> bool:
        try:
            m = self._meetings.get(int(meeting_id))
        except (TypeError, ValueError):
            return False
        return takes_no_more_words((m or {}).get("data"))

    async def erased_meeting_ids(self) -> list:
        return sorted(mid for mid, m in self._meetings.items()
                      if isinstance(m.get("data"), dict) and m["data"].get("artifact_deletion"))

    async def native_for(self, meeting_id):
        """Numeric meeting_id → (native_meeting_id, platform), cross-user (the internal segment
        consumer owns the mapping). Mirrors the SqlAlchemy store so ingest can stamp the live payload."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        m = self._meetings.get(mid)
        if not m or not m.get("native_meeting_id"):
            return None
        return (m["native_meeting_id"], m.get("platform") or "google_meet")

    async def _transcript_doc(self, mid, *, viewer_is_owner: bool, since=None) -> dict:
        """Build the api.v1 ``TranscriptionResponse`` for row ``mid`` — shared by ``get_transcript``
        (native → newest) and ``get_transcript_by_id`` (exact row). Keyed by the row id ``mid``, so a
        by-id read returns exactly that row's segments/notes. Mirrors the real store's viewer-aware
        response projection, ``viewer_is_owner`` included — the fake and the real store must agree on
        what a share recipient receives, since most of the suite drives the fake."""
        from vexa_meeting_api.meeting.record.projection import project_response_data, visible_recordings

        m = self._meetings[mid]
        by_id = dict(m["segments"])
        # Redis-wired (prod-topology) mode: merge the LIVE in-flight hash over the durable rows,
        # exactly like the SqlAlchemy store's read merge.
        if self._redis is not None:
            raw = await self._redis.hgetall(f"meeting:{mid}:segments")
            for v in (raw.values() if isinstance(raw, dict) else []):
                try:
                    seg = json.loads(v.decode() if isinstance(v, (bytes, bytearray)) else v)
                except Exception:
                    continue
                sid = seg.get("segment_id")
                if sid:
                    by_id[sid] = seg
        from vexa_meeting_api.outputs.transcripts.voices_record import mark_lines

        by_id = {sid: dict(s) for sid, s in by_id.items()}
        mark_lines(by_id, m.get("data") or {})
        segments = in_time_order((s for s in by_id.values() if changed_since(s.get("updated_at"), since)),
                                 m["start_time"] or m.get("created_at"))
        return {
            "id": mid,
            "platform": m["platform"],
            "native_meeting_id": m["native_meeting_id"],
            "constructed_meeting_url": m.get("constructed_meeting_url"),
            "status": m["status"],
            "start_time": m["start_time"],
            "end_time": m["end_time"],
            "recordings": visible_recordings(m["data"], viewer_is_owner=viewer_is_owner),
            "notes": m["data"].get("notes"),
            "data": project_response_data(m["data"], viewer_is_owner=viewer_is_owner),
            "segments": [_segment_to_api(s) for s in segments],
        }

    def _running_then_newest(self) -> list:
        return sorted(self._meetings.items(), key=lambda kv: (
            kv[1].get("status") in BOT_RUNNING_STATUSES, kv[1].get("created_at") or "", kv[0]), reverse=True)

    async def get_transcript(self, user_id, platform, native_meeting_id, since=None) -> Optional[dict]:
        # The running one of the caller's own meetings on the link, or else the newest, whose transcript is not
        # deleted, as the real store's SQL picks it; a row reached by the native-keyed path is always the caller's own.
        for mid, m in self._running_then_newest():
            if (share_access.owns(m["user_id"], m.get("data"), user_id) and m.get("platform") == platform
                    and m.get("native_meeting_id") == native_meeting_id
                    and not share_access.deleted(m.get("data"))):
                return await self._transcript_doc(mid, viewer_is_owner=True, since=since)
        return None

    async def get_transcript_by_id(self, user_id, meeting_id, member_workspaces=None,
                                   since=None) -> Optional[dict]:
        """Exact-row transcript authorized by owner OR transcript-viewer OR bound-workspace member (mirrors
        authorize_subscribe) — any other caller → ``None`` (a different tenant's row never leaks)."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        m = self._meetings.get(mid)
        if m is None:
            return None
        data = m.get("data") if isinstance(m.get("data"), dict) else {}
        if share_access.deleted(data):
            return None
        access = share_access.access_of(m.get("user_id"), data, user_id, member_workspaces)
        # Same decision, two uses: whether the read is allowed, and which tier of ``data`` it carries.
        if access is None:
            return None
        return await self._transcript_doc(mid, viewer_is_owner=access == share_access.OWNER, since=since)

    async def retracted_segments(self, meeting_id) -> "dict[str, str]":
        return dict(self._retracted.get(int(meeting_id), {}))

    async def authorize_subscribe(self, user_id, platform, native_meeting_id, member_workspaces=None, *,
                                  meeting_id=None) -> Optional[int]:
        on_link = [(m_id, m) for m_id, m in self._running_then_newest()
                   if meeting_id in (None, m_id) and m.get("platform") == platform and m.get("native_meeting_id") == native_meeting_id
                   and isinstance(m.get("data"), dict) and not share_access.deleted(m["data"])]
        for m_id, m in on_link:
            if share_access.owns(m.get("user_id"), m["data"], user_id):
                return m_id  # (a) owner
        for m_id, m in on_link:
            data = m["data"]
            if member_workspaces and data.get("workspace_id") in member_workspaces:
                return m_id  # (b) member of the bound workspace
            if user_id in (data.get("transcript_viewers") or []):
                return m_id  # (c) redeemed an independent transcript-share link
        return None

    async def search_transcripts(self, user_id, query, *, limit=20, offset=0,
                                 platform=None, native_meeting_id=None, meeting_db_id=None):
        """A DELIBERATELY CRUDE stand-in for Postgres FTS — enough to test the ROUTE's contract
        (owner scoping, filters, paging, hit shape), never the search semantics.

        Case-insensitive whole-word AND matching, quoted phrases, `-term` negation. It does NOT
        stem, does NOT rank by cover density, and does NOT implement `or`. Anything asserting real
        tsquery behaviour must run against Postgres — meeting-api has no `requires_docker` lane
        the way admin-api does, so that assertion lives in this branch's live validation.
        Pretending otherwise here would produce tests that pass while production is wrong.
        """
        import re as _re

        q = (query or "").strip()
        if not q:
            return []

        phrases = _re.findall(r'"([^"]+)"', q)
        rest = _re.sub(r'"[^"]*"', " ", q)
        negations = [w[1:].lower() for w in rest.split() if w.startswith("-") and len(w) > 1]
        terms = [w.lower() for w in rest.split() if not w.startswith("-")]

        def matches(text: str) -> bool:
            low = text.lower()
            words = set(_re.findall(r"\w+", low))
            if any(n in words for n in negations):
                return False
            if not all(p.lower() in low for p in phrases):
                return False
            return all(t in words for t in terms)

        hits = []
        for mid, m in self._meetings.items():
            if not share_access.owns(m["user_id"], m.get("data"), user_id):
                continue          # owner-scoped, fail-closed — mirrors the adapter
            if platform and m["platform"] != platform:
                continue
            # The EXACT row wins over the room code, and is checked first: a caller that has
            # both is asking about one meeting, not about every session held on that link.
            if meeting_db_id is not None:
                if mid != meeting_db_id:
                    continue
            elif native_meeting_id and m["native_meeting_id"] != native_meeting_id:
                continue
            for seg in m["segments"].values():
                text = seg.get("text") or ""
                if not matches(text):
                    continue
                low = text.lower()
                needle = (phrases + terms or [""])[0].lower()
                i = low.find(needle)
                snippet = text if i < 0 else (
                    ("…" if i > 30 else "") + text[max(0, i - 30): i + len(needle) + 60] + "…"
                )
                hits.append({
                    "segment_row_id": seg.get("segment_id"),
                    # `meeting_db_id`, never `meeting_id`: the int row id must not travel under
                    # the name that means the platform's STRING id everywhere else.
                    "meeting_db_id": mid,
                    "platform": m["platform"],
                    "native_meeting_id": m["native_meeting_id"],
                    "start": float(seg.get("start", 0.0)),
                    "end": float(seg.get("end", 0.0)),
                    "speaker": seg.get("speaker"),
                    "language": seg.get("language"),
                    # A flat count, NOT ts_rank_cd — enough to make ordering deterministic in a
                    # test, not a claim about relevance.
                    "rank": float(sum(low.count(t) for t in terms) + len(phrases)),
                    "snippet": snippet,
                    "text": text,
                })
        hits.sort(key=lambda h: (-h["rank"], -h["meeting_db_id"], h["start"]))
        lim = max(1, min(int(limit or 20), 100))
        off = max(0, int(offset or 0))
        return hits[off:off + lim]

    async def ensure_fts_index(self):
        """No index to build without Postgres. The fake always answers 'search works anyway',
        which is exactly the property that makes skipping the real build safe."""
        return {"status": "skipped", "reason": "in-memory store"}

    def _row_or_placeholder(self, meeting_id) -> dict:
        m = self._meetings.get(meeting_id)
        if m is None:
            # An ingested segment for an unknown meeting — seed a placeholder so the segment is
            # not lost (the parent persists by meeting_id regardless; the meeting row exists by
            # the time segments flow). Keep it owner-less until seeded.
            m = self._meetings.setdefault(meeting_id, {
                "user_id": None, "platform": None, "native_meeting_id": None,
                "status": "active", "start_time": None, "end_time": None,
                "bot_container_id": None, "constructed_meeting_url": None,
                "data": {}, "created_at": "", "updated_at": "", "segments": {},
            })
        return m

    async def append_segment(self, meeting_id, segment) -> None:
        if self._redis is not None:
            # Prod-topology mode: live segments land in the redis HASH (+ the db-writer's
            # active_meetings sweep set), exactly like SqlAlchemyTranscriptStore.append_segment;
            # only the db-writer tick moves them into the durable dict.
            from vexa_meeting_api.outputs.transcripts.db_writer import ACTIVE_MEETINGS_KEY, segments_hash_key

            await self._redis.sadd(ACTIVE_MEETINGS_KEY, str(meeting_id))
            await self._redis.hset(
                segments_hash_key(meeting_id), segment["segment_id"], json.dumps(segment)
            )
            return
        self._row_or_placeholder(meeting_id)["segments"][segment["segment_id"]] = segment

    async def changed_after(self, meeting_id, segment_ids, moment) -> "set[str]":
        rows = {**self._row_or_placeholder(meeting_id)["segments"], **await self.live_rows(meeting_id)}
        return changed_after(rows, self._retracted.get(int(meeting_id), {}), segment_ids, moment)

    async def live_rows(self, meeting_id) -> dict:
        """The live tail — HGETALL of the redis hash in prod-topology mode, else the row's dict."""
        if self._redis is not None:
            from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

            raw = await self._redis.hgetall(segments_hash_key(meeting_id))
            return {
                (k.decode() if isinstance(k, bytes) else k): json.loads(v) for k, v in (raw or {}).items()
            }
        return {sid: dict(seg) for sid, seg in self._row_or_placeholder(meeting_id)["segments"].items()}

    def _remember_withdrawn(self, meeting_id, ids) -> None:
        self._retracted.setdefault(int(meeting_id), {}).update(
            {i: iso(datetime.now(timezone.utc)) for i in ids})

    async def delete_segments(self, meeting_id, segment_ids) -> None:
        ids = [str(s) for s in (segment_ids or []) if s]
        if not ids:
            return
        self._remember_withdrawn(meeting_id, ids)
        if self._redis is not None:
            from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

            await self._redis.hdel(segments_hash_key(meeting_id), *ids)
        segs = self._row_or_placeholder(meeting_id)["segments"]
        for sid in ids:
            segs.pop(sid, None)

    async def upsert_segments(self, meeting_id, segments) -> bool:
        """The db-writer's durable sink (the dict stands in for the ``transcriptions`` table):
        upsert by ``segment_id`` — idempotent, a re-flush updates in place. False when the transcript takes no
        more words."""
        m = self._row_or_placeholder(meeting_id)
        if takes_no_more_words(m.get("data")):
            return False
        for seg in segments:
            sid = seg.get("segment_id")
            if sid:
                m["segments"][sid] = dict(seg)
        return True

    async def settle_finalize_retry(self, meeting_id) -> bool:
        """Mirror of the SqlAlchemy store's settle: clear ``transcript_finalize_failed`` on a
        terminal row, recount ``segments_captured``, re-derive ``service_provenance``."""
        from vexa_meeting_api.bots.lifecycle.provenance import settle_finalize_retry_data

        try:
            m = self._meetings.get(int(meeting_id))
        except (TypeError, ValueError):
            return False
        if not m or m.get("status") not in ("completed", "failed"):
            return False
        data = settle_finalize_retry_data(
            m["status"], dict(m.get("data") or {}), len(m["segments"]), "2026-06-20T10:00:00Z",
        )
        if data is None:
            return False
        m["data"] = data
        return True

    async def start_transcription_run(self, user_id, meeting_id, *, lease_sec, counted=True):
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts import transcription_run
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        if self._redis is not None and await self._redis.hlen(segments_hash_key(meeting_id)):
            return {"refused": "unsaved"}
        m = self._meetings.get(int(meeting_id))
        if m is None or not share_access.owns(m.get("user_id"), m.get("data"), user_id):
            return {"refused": "not_found"}
        now = datetime.now(timezone.utc)
        refused = transcription_run.refusal(m["status"], m["data"], now, counted=counted)
        if refused:
            return {"refused": refused}
        run = m["data"][transcription_run.FIELD] = transcription_run.started(
            m["data"], now, lease_sec, counted=counted)
        return {"run_id": run["id"]}

    def _finish_transcription_run(self, meeting_id, run_id, **outcome) -> bool:
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts import transcription_run

        m = self._meetings.get(int(meeting_id))
        if m is None or not transcription_run.holds(m["status"], m["data"], run_id):
            return False
        for key in ("voices", "voices_lines"):
            if key in outcome:
                m["data"][key] = outcome.pop(key)
        m["data"][transcription_run.FIELD] = transcription_run.finished(
            m["data"][transcription_run.FIELD], datetime.now(timezone.utc), **outcome)
        return True

    async def speech_rows(self, meeting_id) -> dict:
        from datetime import datetime

        from vexa_meeting_api.outputs.transcripts import transcription_run

        m = self._meetings[int(meeting_id)]
        fields = ("segment_id", "start", "end", "text", "speaker", "language", "session_uid", "source")
        start = m.get("start_time")
        return {
            "rows": [{k: s.get(k) for k in fields} for s in m["segments"].values() if s.get("source") != "chat"],
            "started_at": datetime.fromisoformat(start.replace("Z", "+00:00")).timestamp() if start else None,
            "run": m["data"].get(transcription_run.FIELD) or {},
            "voices": m["data"].get("voices") or {},
            "voices_lines": m["data"].get("voices_lines") or {},
        }

    async def replace_transcript(self, meeting_id, run_id, segments, *, replaced, outcome) -> Optional[str]:
        from vexa_meeting_api.outputs.transcripts import transcription_run

        m = self._meetings.get(int(meeting_id))
        from vexa_meeting_api.outputs.transcripts import transcription_run, voices_record

        if m is not None and transcription_run.holds(m["status"], m["data"], run_id) \
                and voices_record.refused_by_no(m["data"], outcome):
            return "withdrawn"
        if m is not None and (await self.speech_rows(meeting_id))["rows"] != replaced:
            return "changed"
        if not self._finish_transcription_run(meeting_id, run_id, state="done", segments=len(segments), **outcome):
            return transcription_run.lost_because(m["data"]) if m is not None else "not_found"
        chat = {sid: s for sid, s in m["segments"].items() if s.get("source") == "chat"}
        m["segments"] = {**chat, **{s["segment_id"]: dict(s) for s in segments}}
        self._remember_withdrawn(meeting_id, [r["segment_id"] for r in replaced if r["segment_id"] not in m["segments"]])
        return None

    async def fail_transcription_run(self, meeting_id, run_id, reason) -> None:
        self._finish_transcription_run(meeting_id, run_id, state="failed", reason=reason)

    async def refuse_voices(self, user_id, meeting_id) -> Optional[dict]:
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts import voices_record

        m = self._meetings.get(int(meeting_id))
        if m is None or not share_access.owns(m.get("user_id"), m.get("data"), user_id):
            return None
        back = voices_record.restored((await self.speech_rows(meeting_id))["rows"], m["data"])
        for row in back:
            m["segments"][row["segment_id"]]["speaker"] = row["speaker"]
        m["data"]["voices"] = voices_record.withdrawn(datetime.now(timezone.utc))
        m["data"].pop("voices_lines", None)
        return {"lines_restored": len(back), "voices": m["data"]["voices"]}

    async def note_voices(self, meeting_id, state) -> bool:
        m = self._meetings.get(int(meeting_id))
        if m is None or (m["data"].get("voices") or {}).get("state") == "withdrawn":
            return False
        shown = m["data"].get("voices") or {}
        m["data"]["voices"] = {**shown, "names": shown.get("names") or {}, "state": state}
        return True

    async def meetings_with_gaps(self, ended_after, now, *, most=20) -> list:
        from vexa_meeting_api.outputs.transcripts import gap_fill

        return [{"id": mid, "user_id": m["user_id"]} for mid, m in self._meetings.items()
                if gap_fill.wanted(m["status"], m.get("data") or {}, now)][:most]

    async def start_gap_fill(self, meeting_id, now, *, lease_sec) -> Optional[dict]:
        from vexa_meeting_api.outputs.transcripts import gap_fill
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        if self._redis is not None and await self._redis.hlen(segments_hash_key(meeting_id)):
            return None
        m = self._meetings.get(int(meeting_id))
        data = gap_fill.begun(m["status"], dict(m["data"]), now, lease_sec) if m else None
        if data is None:
            return None
        m["data"] = data
        return {"run_id": data["gap_fill"]["run"]["id"], "gaps": data["transcript_gaps"], "fill": data["gap_fill"]}

    async def transcribed_since(self, meeting_id, moment) -> bool:
        """A row seeded without ``created_at`` counts as stored just now."""
        from datetime import datetime, timezone

        after = datetime.fromtimestamp(moment, timezone.utc)
        return any(s.get("source") == "deferred" and (s.get("created_at") or after) >= after
                   for s in self._meetings[int(meeting_id)]["segments"].values())

    async def fail_gap_fill(self, meeting_id, run_id) -> None:
        from vexa_meeting_api.outputs.transcripts import gap_fill

        m = self._meetings.get(int(meeting_id))
        data = gap_fill.failed(m["status"], dict(m["data"]), run_id) if m else None
        if data is not None:
            m["data"] = data

    async def save_gap_fill(self, meeting_id, run_id, fill, *, rows, gaps, heard_in) -> bool:
        from vexa_meeting_api.outputs.transcripts import gap_fill

        m = self._meetings.get(int(meeting_id))
        data = gap_fill.filled(m["status"], dict(m["data"]), run_id, fill, gaps, heard_in) if m else None
        if data is None or rows and await self.transcribed_since(meeting_id, min(r["start"] for r in rows)):
            return False
        m["segments"].update({r["segment_id"]: dict(r) for r in rows})
        m["data"] = data
        return True

    async def _erasable(self, user_id, meeting_id, name, all_with_this_name, account):
        from vexa_meeting_api.outputs.transcripts import one_speaker
        from vexa_meeting_api.outputs.transcripts.db_writer import segments_hash_key

        m = self._meetings.get(int(meeting_id))
        if m is None or not share_access.deletable(m.get("user_id"), m.get("data"), user_id, account):
            return "not_found"
        refused = one_speaker.refusal(m["status"], m["data"], datetime.now(timezone.utc), name,
                                      all_with_this_name=all_with_this_name)
        if refused is None:
            self._assert_not_held(user_id, int(meeting_id))
            if self._redis is not None and await self._redis.hlen(segments_hash_key(meeting_id)):
                return "unsaved"
        return refused

    async def begin_speaker_erase(self, user_id, meeting_id, name, *, all_with_this_name, silence=None,
                                  account=False) -> dict:
        from vexa_meeting_api.outputs.silence import record

        refused = await self._erasable(user_id, meeting_id, name, all_with_this_name, account)
        if refused:
            return {"refused": refused}
        m = self._meetings[int(meeting_id)]
        begun = {"run": dict(m["data"].get("transcription_run") or {})}
        if silence is None:
            return begun
        rows = [s for s in m["segments"].values() if s.get("source") != "chat"]
        m["data"], answer = record.planned(m["data"], rows, silence["earlier"], name, silence["store"],
                                           datetime.now(timezone.utc))
        return answer if answer.get("refused") else {**begun, **answer}

    async def erase_speaker(self, user_id, meeting_id, name, *, all_with_this_name, run, versions,
                            version_segments, scrubbed_before, silencing=None, account=False) -> dict:
        from vexa_meeting_api.outputs.silence import record
        from vexa_meeting_api.outputs.transcripts import one_speaker

        refused = await self._erasable(user_id, meeting_id, name, all_with_this_name, account)
        if refused:
            return {"refused": refused}
        mid = int(meeting_id)
        m = self._meetings[mid]
        if (m["data"].get("transcription_run") or {}) != run:
            return {"refused": "changed"}
        data = record.after_words_erased(m["data"], datetime.now(timezone.utc), silencing)
        if data is None:
            return {"refused": "changed"}
        rows = list(m["segments"].values())
        theirs = [s for s in rows if one_speaker.is_said_by(name, s)]
        before = {"id": mid, "user_id": m["user_id"], "platform": m["platform"],
                  "native_meeting_id": m["native_meeting_id"], "data": m["data"]}
        m["data"], answer = one_speaker.outcome(
            data, rows, theirs, datetime.now(timezone.utc), name=name, versions=versions,
            version_segments=version_segments, scrubbed_before=scrubbed_before)
        m["segments"] = {sid: s for sid, s in m["segments"].items() if not one_speaker.is_said_by(name, s)}
        return {**answer, "row": before, "silencing": record.shown(m["data"])}

    async def change_silencing(self, meeting_id, change, *, destroys=False):
        m = self._meetings.get(int(meeting_id))
        if m is None:
            return None
        if destroys:
            self._assert_not_held(m["user_id"], int(meeting_id))
        m["data"], result = change(m["data"])
        return result

    async def note_silencing(self, meeting_id) -> None:
        self._to_silence.add(int(meeting_id))

    async def silencing_settled(self, meeting_id) -> None:
        self._to_silence.discard(int(meeting_id))

    async def silencings_noted(self) -> list:
        return sorted(self._to_silence)

    async def find_silencings(self) -> list:
        from vexa_meeting_api.outputs.silence.record import UNFINISHED

        return sorted(mid for mid, m in self._meetings.items()
                      if (m["data"].get("recording_silencing") or {}).get("state") in UNFINISHED)

    async def remember_refusal(self, meeting_id, name) -> None:
        from vexa_meeting_api.outputs.transcripts import refusals

        m = self._meetings.get(int(meeting_id))
        if m is not None:
            m["data"] = refusals.remembered(m["data"], name)
        self._refused_in.add(int(meeting_id))

    async def forget_refusal(self, meeting_id, name) -> None:
        from vexa_meeting_api.outputs.transcripts import refusals

        m = self._meetings[int(meeting_id)]
        m["data"] = refusals.forgotten(m["data"], name)

    async def refusals_noted(self, *, search=False) -> list:
        kept = {mid for mid, m in self._meetings.items() if "refused_speakers" in m["data"]} if search else set()
        return sorted(self._refused_in | kept)

    async def refusals_settled(self, meeting_id) -> None:
        self._refused_in.discard(int(meeting_id))

    async def refusals_of(self, meeting_id) -> "dict | None":
        from vexa_meeting_api.outputs.transcripts import refusals

        m = self._meetings.get(int(meeting_id))
        if m is None:
            return None
        ended = datetime.fromisoformat(m["end_time"].replace("Z", "+00:00")) if m.get("end_time") else None
        return {"user_id": m["user_id"], "status": m["status"], "names": refusals.names(m["data"]),
                "seen": refusals.seen_names(m["data"]) | {s.get("speaker") for s in m["segments"].values()},
                "ended_s_ago": None if ended is None else (datetime.now(timezone.utc) - ended).total_seconds()}

    async def forget_live_transcript(self, meeting_id, segment_ids) -> None:
        from vexa_meeting_api.outputs.transcripts.cursor import retracted_key
        from vexa_meeting_api.outputs.transcripts.ports import erased_meeting_cache_keys

        if self._redis is not None:
            await self._redis.delete(
                *(k for k in erased_meeting_cache_keys(meeting_id) if k != retracted_key(meeting_id)))
            await self._redis.srem("active_meetings", str(meeting_id))
        self._remember_withdrawn(meeting_id, segment_ids)

    async def speaker_was_erased(self, meeting_id) -> bool:
        return bool((self._meetings.get(int(meeting_id)) or {}).get("data", {}).get(SPEAKERS_ERASED_FIELD))

    async def fail_upload(self, meeting_id, fault):
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts.import_ import failed_upload

        m = self._meetings.get(int(meeting_id))
        data = failed_upload(m["platform"], m["status"], m["data"], fault) if m else None
        if data is None:
            return None
        m.update(status="failed", data=data,
                 end_time=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
        return self._planned_row(int(meeting_id))

    async def fail_overdue_uploads(self, now):
        from vexa_meeting_api.outputs.transcripts.import_ import upload_overdue

        overdue = [mid for mid, m in self._meetings.items()
                   if m["platform"] == "upload" and m["status"] == "idle" and upload_overdue(m["data"], now)]
        return [await self.fail_upload(mid, {"source": "upload", "kind": "interrupted"}) for mid in overdue]

    async def complete_transcript_import(self, user_id, meeting_id, *, segments, started_at,
                                        ended_at, source, session_uid):
        """Mirror of the SqlAlchemy store's import — same owner scope, same idempotency on
        ``session_uid``, same FSM refusal, same row shape afterwards. Most of the suite drives this
        fake, so the two must agree on every branch a caller can observe."""
        from datetime import datetime as _now_dt
        from datetime import timezone

        from vexa_meeting_api.outputs.transcripts.import_ import IN_FLIGHT_STATUSES

        def _iso(dt):
            return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        m = self._meetings.get(mid)
        if m is None or not share_access.owns(m.get("user_id"), m.get("data"), user_id):
            return None  # owner-scoped: not-yours is indistinguishable from not-there
        data = m["data"] if isinstance(m.get("data"), dict) else {}
        prior = data.get("transcript_import")
        if isinstance(prior, dict) and prior.get("session_uid") == session_uid:
            return {
                "meeting_id": mid, "imported": False, "status": m["status"],
                "segments_imported": int(prior.get("segments") or 0),
                "start_time": m["start_time"], "end_time": m["end_time"],
                "session_uid": session_uid, "source": prior.get("source") or source,
                "imported_at": prior.get("imported_at"),
            }
        if m["status"] in IN_FLIGHT_STATUSES:
            return {"error": "conflict", "status": m["status"]}
        if data.get(SPEAKERS_ERASED_FIELD):
            return {"error": "speaker_erased"}
        if m["status"] in ("completed", "failed"):
            self._assert_not_held(user_id, mid)

        written = 0
        for seg in segments:
            sid = seg.get("segment_id")
            if not sid:
                continue
            m["segments"][sid] = dict(seg)
            written += 1
        m["status"] = "completed"
        m["start_time"] = _iso(started_at)
        m["end_time"] = _iso(ended_at)
        data["transcript_import"] = {
            "source": source, "session_uid": session_uid, "segments": written,
            "started_at": m["start_time"], "ended_at": m["end_time"],
            "imported_at": _iso(_now_dt.now(timezone.utc)),
        }
        data["segments_captured"] = len(m["segments"])
        m["data"] = data
        return {
            "meeting_id": mid, "imported": True, "status": "completed",
            "segments_imported": written, "segments_captured": data["segments_captured"],
            "start_time": m["start_time"], "end_time": m["end_time"],
            "platform": m["platform"], "native_meeting_id": m["native_meeting_id"],
            "session_uid": session_uid, "source": source,
            "imported_at": data["transcript_import"]["imported_at"],
        }


class FakeRedisBus:
    """A ``RedisBus`` over fakeredis. Wraps a fakeredis async client for stream read/ack/publish,
    plus ``xadd`` (test-only) to enqueue stream messages and a ``published`` log of ``:mutable``
    payloads for assertions."""

    def __init__(self, client):
        self._client = client
        self.published: list[tuple[str, str]] = []  # (channel, raw_json)

    async def xadd(self, stream: str, payload: dict) -> str:
        """Enqueue one stream message (the bot's XADD). ``payload`` is the inner JSON; the stream
        field is ``payload`` (the parent's stream field name)."""
        return await self._client.xadd(stream, {"payload": json.dumps(payload)})

    async def read_segments(self, *, group, consumer, stream, count=10):
        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass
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
        """#636: mirror of ``RedisStreamBus.reclaim_orphans`` over ``fakeredis.aioredis`` (which
        supports XAUTOCLAIM ≥ 2.21). Reclaims idle delivered-but-un-acked entries into ``consumer``."""
        from vexa_meeting_api.outputs.transcripts.redis_bus import _decode_claimed
        try:
            await self._client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except Exception:
            pass
        resp = await self._client.xautoclaim(
            name=stream, groupname=group, consumername=consumer,
            min_idle_time=min_idle_ms, start_id="0-0", count=count,
        )
        return _decode_claimed(resp)

    async def times_delivered(self, *, group, stream, message_id) -> int:
        """XPENDING for the one entry: Redis counts each time it hands an entry out."""
        waiting = await self._client.xpending_range(
            name=stream, groupname=group, min=message_id, max=message_id, count=1)
        return int(waiting[0]["times_delivered"]) if waiting else 0

    async def list_consumers(self, *, group, stream):
        """#660: mirror of ``RedisStreamBus.list_consumers`` over ``fakeredis.aioredis`` (which
        supports XINFO CONSUMERS and advances ``idle`` with wall-clock). Degrades to ``[]`` when the
        group does not exist yet (NOGROUP), like the real adapter."""
        from redis.exceptions import ResponseError

        try:
            resp = await self._client.xinfo_consumers(stream, group)
        except ResponseError as e:
            if "nogroup" in str(e).lower():
                return []
            raise
        out: list[dict] = []
        for entry in resp or []:
            name = entry.get("name")
            out.append({
                "name": name.decode() if isinstance(name, bytes) else name,
                "pending": int(entry.get("pending") or 0),
                "idle": int(entry.get("idle") or 0),
            })
        return out

    async def delete_consumer(self, *, group, stream, consumer):
        return await self._client.xgroup_delconsumer(stream, group, consumer)

    async def ack(self, *, group, stream, message_ids):
        if message_ids:
            await self._client.xack(stream, group, *message_ids)

    async def publish(self, channel, data):
        self.published.append((channel, data))
        return await self._client.publish(channel, data)

    async def settle_chat_send(self, request_id, *, meeting_id, posted, reason=None):
        """``RedisBus.settle_chat_send`` over the wrapped fakeredis client."""
        from vexa_meeting_api.outputs.chat.delivery import ChatDeliveryLedger

        return await ChatDeliveryLedger(self._client).settle(
            request_id, meeting_id=meeting_id, posted=posted, reason=reason)
