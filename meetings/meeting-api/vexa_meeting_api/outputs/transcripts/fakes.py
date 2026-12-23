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
import zlib
from datetime import datetime, timezone
from typing import Optional

from vexa_meeting_api.meeting.record.retained_context import list_fields, observed_names
from vexa_meeting_api.meeting.sharing import access_list as share_access
from vexa_meeting_api.outputs.transcripts.cursor import changed_after, changed_since, iso, parse_instant
from vexa_meeting_api.outputs.transcripts.ports import ACCOUNT_ERASED_FIELD, ARTIFACT_DELETION_FIELD, deletion_stamp
from vexa_meeting_api.outputs.transcripts.segment_time import in_time_order


def _segment_to_api(seg: dict) -> dict:
    """A stored segment → api.v1 ``TranscriptionSegment`` (start/end/text/language required)."""
    out = {
        "start": float(seg.get("start", 0.0)),
        "end": float(seg.get("end", 0.0)),
        "text": seg.get("text", ""),
        "language": seg.get("language"),
    }
    for k in ("speaker", "speaker_key", "completed", "segment_id", "source", "absolute_start_time", "absolute_end_time"):
        if seg.get(k) is not None:
            out[k] = seg[k]
    return out



#: The planned-call keys a room writes on its meeting row (rooms, F1).
ROOM_PLAN_KEYS = ("room", "agenda", "calendar_event_ref", "end_at", "cancelled_at")

class InMemoryTranscriptStore:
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
        # {meeting_id: {segment_id: when}}: the withdrawn segments ``?since=`` reports.
        self._retracted: dict[int, dict[str, str]] = {}
        # Optional live-segment redis (fakeredis in tests) — mirrors the prod adapter's split
        # between the in-flight hash (redis) and the durable rows (the dict standing in for PG).
        self._redis = redis_client

    def seed_meeting(
        self,
        *,
        user_id: int,
        platform: str,
        native_meeting_id: str,
        status: str = "active",
        meeting_id: Optional[int] = None,
        start_time: Optional[str] = "2026-06-20T09:00:00Z",
        end_time: Optional[str] = None,
        bot_container_id: Optional[str] = None,
        data: Optional[dict] = None,
        created_at: str = "2026-06-20T08:59:00Z",
        updated_at: str = "2026-06-20T09:00:05Z",
        constructed_meeting_url: Optional[str] = None,
        segments: Optional[list[dict]] = None,
    ) -> int:
        mid = meeting_id if meeting_id is not None else self._next_id
        self._next_id = max(self._next_id, mid + 1)
        self._meetings[mid] = {
            "user_id": user_id,
            "platform": platform,
            "native_meeting_id": native_meeting_id,
            "status": status,
            "start_time": start_time,
            "end_time": end_time,
            "bot_container_id": bot_container_id,
            "constructed_meeting_url": constructed_meeting_url,
            "data": dict(data or {}),
            "created_at": created_at,
            "updated_at": updated_at,
            "segments": {s["segment_id"]: s for s in (segments or [])},
        }
        return mid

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
        data = (m or {}).get("data")
        return isinstance(data, dict) and bool(data.get("artifact_deletion"))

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

    def _find(self, user_id, platform, native_meeting_id) -> Optional[int]:
        # NEWEST-first, exactly like the SqlAlchemy store (``order_by(Meeting.created_at.desc())``): a user
        # with several rows on the SAME native link resolves to the LATEST run. This faithfully mirrors the
        # symptom-2 ambiguity — the native path can only ever address the newest row, which is precisely
        # why the by-ROW-id read path exists (P0). Tiebreak on the id so the pick is deterministic.
        matches = [
            (mid, m) for mid, m in self._meetings.items()
            if share_access.owns(m["user_id"], m.get("data"), user_id)
            and m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda kv: (kv[1].get("created_at") or "", kv[0]), reverse=True)
        return matches[0][0]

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

    async def get_transcript(self, user_id, platform, native_meeting_id, since=None) -> Optional[dict]:
        mid = self._find(user_id, platform, native_meeting_id)
        if mid is None:
            return None
        deletion = (self._meetings[mid].get("data") or {}).get("artifact_deletion") or {}
        if deletion and deletion.get("state", "completed") == "completed":
            return None
        # ``_find`` matches on ``m["user_id"] == user_id`` (mirroring the real store's SQL), so a row
        # reached by the native-keyed path is always the caller's own.
        return await self._transcript_doc(mid, viewer_is_owner=True, since=since)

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

    async def listen_calls(self, user_id, *, member_workspaces=None, held_ids=(),
                           statuses=()) -> "list[dict]":
        """Mirror of the SqlAlchemy store's narrow listening read: running calls on each access branch
        plus the held ids, each with its access label and a feed mark. The fake's mark is a digest of
        the call's segments (the durable dict and the live hash), so a test that edits a segment in
        place moves it exactly as a feed append does in production."""
        held = {int(i) for i in (held_ids or ())}
        out = []
        for mid, m in sorted(self._meetings.items()):
            data = m.get("data") if isinstance(m.get("data"), dict) else {}
            access = None if share_access.deleted(data) else share_access.access_of(
                m.get("user_id"), data, user_id, member_workspaces)
            running = m["status"] in tuple(statuses or ())
            if mid not in held and not (running and access):
                continue
            if access is None:
                out.append({"id": mid, "access": None})   # held, not theirs: its id alone
                continue
            mark = None
            if access and running:
                parts = json.dumps(m.get("segments") or {}, sort_keys=True, default=str)
                if self._redis is not None:
                    raw = await self._redis.hgetall(f"meeting:{mid}:segments")
                    parts += json.dumps({str(k): str(v) for k, v in (raw or {}).items()}, sort_keys=True)
                mark = format(zlib.crc32(parts.encode()), "08x")
            out.append({"id": mid, "user_id": m.get("user_id"), "status": m["status"],
                        "platform": m["platform"], "native_meeting_id": m["native_meeting_id"],
                        "title": data.get("title") or "", "workspace_id": data.get("workspace_id"),
                        "access": access, "mark": mark})
        return out

    async def find_owned_native_meetings(self, user_id, platform, native_meeting_id):
        rows = [{"id": mid, "status": m["status"], "created_at": m.get("created_at")}
                for mid, m in self._meetings.items()
                if share_access.owns(m.get("user_id"), m.get("data"), user_id)
                and (m["platform"], m["native_meeting_id"]) == (platform, native_meeting_id)]
        return sorted(rows, key=lambda r: (str(r["created_at"] or ""), r["id"]), reverse=True)

    async def list_meetings(self, user_id, *, status=None, platform=None, limit=None, offset=None,
                            member_workspaces=None, list_view=False, meeting_id=None, slim=False,
                            metadata_filter=None, live=False, updated_after=None):
        from vexa_meeting_api.doors.outbound.stored_text import Budget
        from vexa_meeting_api.meeting.record.projection import DEFAULT_LIST_LIMIT, has_capture, list_order_key, project_list_data
        mws = member_workspaces or set()

        def metadata_matches(m):
            """Mirror of the adapter's JSONB `@>` on `data.metadata`: every key in the filter must
            be present with an equal value. Containment, not equality — extra keys on the row do
            not disqualify it."""
            if not metadata_filter:
                return True
            data = m.get("data") if isinstance(m.get("data"), dict) else {}
            stored = data.get("metadata")
            if not isinstance(stored, dict):
                return False
            return all(stored.get(k) == v for k, v in metadata_filter.items())

        def accessible(m):
            data = m.get("data") if isinstance(m.get("data"), dict) else {}
            return (share_access.owns(m["user_id"], m.get("data"), user_id)
                    or user_id in (data.get("transcript_viewers") or [])
                    or data.get("workspace_id") in mws)
        rows = [
            (mid, m) for mid, m in self._meetings.items()
            if accessible(m)
            and (status is None or (m["status"] in status
                                    if isinstance(status, (list, tuple, set, frozenset))
                                    else m["status"] == status))
            and (meeting_id is None or mid == meeting_id)
            and (platform is None or m["platform"] == platform)
            and (updated_after is None or not (at := parse_instant(m["updated_at"])) or at > updated_after)
            and metadata_matches(m)
        ]
        if list_view:
            # #1222: the USER-FACING list orders by (non-terminal pin, event time) — the meeting
            # happening now leads, never buried at its calendar-import created_at. Mirrors the real
            # store's SQL ordering via the shared projection helper; id desc as a stable tiebreak.
            rows.sort(key=lambda kv: (*list_order_key({**kv[1], "id": kv[0]}), kv[0]), reverse=True)
        else:
            # Internal enumeration (get-by-id filter, /bots/status, calendar sync): unchanged —
            # newest first (by created_at desc, then id desc as a stable tiebreak).
            rows.sort(key=lambda kv: (kv[1]["created_at"], kv[0]), reverse=True)
        if offset:
            rows = rows[offset:]
        if list_view:
            # #584: mirror the real store — default page size + over-fetch-by-1 for honest has_more.
            effective_limit = limit if limit is not None else DEFAULT_LIST_LIMIT
            has_more = len(rows) > effective_limit
            rows = rows[:effective_limit]
        else:
            if limit:
                rows = rows[:limit]
            has_more = False

        budget = Budget.of_a_list()

        def _row(mid, m):
            # One ownership decision per row, feeding both `shared` and the projection's viewer tier
            # (mirrors the real store's `_row`).
            is_owner = share_access.owns(m["user_id"], m.get("data"), user_id)
            row = {
                "id": mid,
                "user_id": m["user_id"],
                "platform": m["platform"],
                "native_meeting_id": m["native_meeting_id"],
                "constructed_meeting_url": m.get("constructed_meeting_url"),
                "status": m["status"],
                "bot_container_id": m.get("bot_container_id"),
                "start_time": m["start_time"],
                "end_time": m["end_time"],
                # api.v1 MeetingResponse declares these at top level; the values live in `data`.
                "completion_reason": (m.get("data") or {}).get("completion_reason") if isinstance(m.get("data"), dict) else None,
                "failure_stage": (m.get("data") or {}).get("failure_stage") if isinstance(m.get("data"), dict) else None,
                "has_capture": has_capture(m.get("data"), viewer_is_owner=is_owner),
                "shared": not is_owner,
                "created_at": m["created_at"],
                "updated_at": m["updated_at"],
                # #584 list_view / #803 slim: both drop the heavy detail keys and keep the light
                # metadata. Only a caller that genuinely renders full `data` leaves both off.
                # The response omissions are viewer-aware — the owner keeps their own webhook config.
                "data": project_list_data(m["data"], viewer_is_owner=is_owner, budget=budget) if (list_view or slim)
                else m["data"],
                **(list_fields(m["data"]) if (list_view or slim) else {}),
            }
            return row

        result = [_row(mid, m) for mid, m in rows]
        return (result, has_more) if list_view else result

    async def completion_summary(self, user_id, *, since, until, platform=None) -> dict:
        from collections import Counter

        from vexa_meeting_api.meeting.record.projection import completion_counts

        tally = Counter(
            (m["status"], (m.get("data") or {}).get("completion_reason"))
            for m in self._meetings.values()
            if share_access.owns(m["user_id"], m.get("data"), user_id)
            and (platform is None or m["platform"] == platform)
            and since <= parse_instant(m["created_at"]) < until)
        return completion_counts([(status, reason, n) for (status, reason), n in tally.items()])

    async def authorize_subscribe(self, user_id, platform, native_meeting_id, member_workspaces=None) -> Optional[int]:
        mid = self._find(user_id, platform, native_meeting_id)
        if mid is not None:
            return mid  # (a) owner
        for m_id, m in self._meetings.items():
            if not (m.get("platform") == platform and m.get("native_meeting_id") == native_meeting_id
                    and isinstance(m.get("data"), dict)):
                continue
            data = m["data"]
            if member_workspaces and data.get("workspace_id") in member_workspaces:
                return m_id  # (b) member of the bound workspace
            if user_id in (data.get("transcript_viewers") or []):
                return m_id  # (c) redeemed an independent transcript-share link
        return None

    async def get_meeting_participants(self, user_id, platform, native_meeting_id):
        """Mirror of ``SqlAlchemyTranscriptStore.get_meeting_participants``: the owned row's
        ``data['attendees']`` verbatim, plus DISTINCT non-empty segment speakers ordered by first
        utterance. Reads the DURABLE segment dict only — never the live redis hash — because the
        real adapter reads Postgres rows only; a fake that saw more than the adapter would make a
        test pass that production fails."""
        mid = self._find(user_id, platform, native_meeting_id)
        if mid is None:
            return None
        m = self._meetings[mid]
        first_at: dict[str, float] = {}
        for seg in m["segments"].values():
            name = seg.get("speaker")
            if not isinstance(name, str) or not name.strip():
                continue
            start = seg.get("start", seg.get("start_time", 0.0)) or 0.0
            if name not in first_at or start < first_at[name]:
                first_at[name] = start
        attendees = (m.get("data") or {}).get("attendees")
        return {
            "meeting_id": mid,
            "invited": attendees if isinstance(attendees, list) else [],
            "speakers": sorted(first_at, key=lambda n: (first_at[n], n)),
            "observed": observed_names(m.get("data")),
        }

    def _find_selected(self, user_id, platform, native_meeting_id, meeting_id):
        if meeting_id is None:
            return self._find(user_id, platform, native_meeting_id)
        row = self._meetings.get(meeting_id)
        return meeting_id if row and row["user_id"] == user_id and row["platform"] == platform and row["native_meeting_id"] == native_meeting_id else None

    async def bind_workspace(self, user_id, platform, native_meeting_id, workspace_id, *, meeting_id=None):
        mid = self._find_selected(user_id, platform, native_meeting_id, meeting_id)
        if mid is None:
            return None
        self._meetings[mid]["data"]["workspace_id"] = workspace_id
        return workspace_id

    def _mint_share_on(self, mid, mode, allowed_emails, expires_in_sec):
        """The grant, once, for both address shapes — mirrors the SqlAlchemy store's ``_mint_share_on``."""
        from vexa_meeting_api.meeting.sharing.grant import build_share_grant

        if mid is None or mid not in self._meetings:
            return None
        grant, secret = build_share_grant(mode, allowed_emails, expires_in_sec)
        self._meetings[mid]["data"].setdefault("share_grants", []).append(grant)
        return {"id": grant["id"], "token": f"{mid}.{secret}",
                "mode": mode, "expires_at": grant["expires_at"]}

    async def mint_transcript_share(self, user_id, platform, native_meeting_id, *,
                                    mode="open", allowed_emails=None, expires_in_sec=86400):
        return self._mint_share_on(self._find(user_id, platform, native_meeting_id),
                                   mode, allowed_emails, expires_in_sec)

    async def mint_transcript_share_by_id(self, user_id, meeting_id, *,
                                          mode="open", allowed_emails=None, expires_in_sec=86400):
        """Owner-scoped by primary key. A row that is not this caller's reads exactly like one that
        does not exist — the store never tells a non-owner that an id is taken."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        row = self._meetings.get(mid)
        if row is None or not share_access.owns(row.get("user_id"), row.get("data"), user_id):
            return None
        return self._mint_share_on(mid, mode, allowed_emails, expires_in_sec)

    async def redeem_transcript_share(self, user_id, user_email, token):
        from vexa_meeting_api.meeting.sharing.grant import secret_hash, validate_transcript_grant
        if not token or "." not in token:
            return None
        mid_s, secret = token.split(".", 1)
        try:
            mid = int(mid_s)
        except ValueError:
            return None
        m = self._meetings.get(mid)
        if not m:
            return None
        grant = next((g for g in m["data"].get("share_grants", []) if g.get("secret_hash") == secret_hash(secret)), None)
        if not grant:
            return {"error": "invalid"}
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        err = validate_transcript_grant(grant, user_email) or share_access.redeem_refusal(
            m["data"], user_id, grant)
        if err:
            return {"error": err}
        share_access.record_redeem(m["data"], user_id, user_email, grant)
        return {"meeting_id": mid, "ok": True}

    def _owned_row_edit(self, user_id, meeting_id, edit):
        """Mirror of the SqlAlchemy store's owner-scoped row edit: absent and foreign read alike."""
        try:
            mid = int(meeting_id)
        except (TypeError, ValueError):
            return None
        row = self._meetings.get(mid)
        if row is None or not share_access.owns(row.get("user_id"), row.get("data"), user_id):
            return None
        data = dict(row["data"])
        result = edit(data, mid, row["user_id"])
        if result is None:
            return None
        row["data"] = data
        return result

    async def stamp_share_mail(self, user_id, meeting_id, grant_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        self._owned_row_edit(user_id, meeting_id, lambda d, mid, owner: share_access.stamp_mail(d, str(grant_id)))

    async def count_share_mails_since(self, user_id, since_iso):
        n = 0
        for m in self._meetings.values():
            if m.get("user_id") != user_id:
                continue
            for g in (m.get("data") or {}).get("share_grants") or []:
                if str(g.get("mailed_at") or "") >= str(since_iso):
                    n += 1
        return n

    async def backfill_share_roster(self, user_id, meeting_id, emails):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            share_access.backfill_roster(d, emails, owner_id=owner)
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def get_share_access(self, user_id, meeting_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access
        return self._owned_row_edit(user_id, meeting_id, lambda d, mid, owner: share_access.access_view(
            d, meeting_id=mid, owner_id=owner))

    async def revoke_share_grant(self, user_id, meeting_id, grant_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            if not share_access.revoke_grant(d, str(grant_id)):
                return None
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def remove_share_viewer(self, user_id, meeting_id, viewer_id):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            if not share_access.remove_viewer(d, int(viewer_id)):
                return None
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def set_share_settings(self, user_id, meeting_id, *, recording):
        from vexa_meeting_api.meeting.sharing import access_list as share_access

        def edit(d, mid, owner):
            share_access.set_settings(d, recording=recording)
            return share_access.access_view(d, meeting_id=mid, owner_id=owner)
        return self._owned_row_edit(user_id, meeting_id, edit)

    async def connect_doc(self, user_id, platform, native_meeting_id, doc, *, meeting_id=None):
        from vexa_meeting_api.outputs.transcripts.adapters import _upsert_doc

        mid = self._find_selected(user_id, platform, native_meeting_id, meeting_id)
        if mid is None:
            return None
        data = self._meetings[mid]["data"]
        docs = _upsert_doc(list(data.get("docs", [])), doc)
        data["docs"] = docs
        return docs

    async def disconnect_doc(self, user_id, platform, native_meeting_id, path, *, meeting_id=None):
        from vexa_meeting_api.outputs.transcripts.adapters import _remove_doc

        mid = self._find_selected(user_id, platform, native_meeting_id, meeting_id)
        if mid is None:
            return None
        data = self._meetings[mid]["data"]
        docs = _remove_doc(list(data.get("docs", [])), path)
        data["docs"] = docs
        return docs

    async def set_intent(self, user_id, platform, native_meeting_id, status, scheduled_at=None, *, meeting_id=None):
        mid = self._find_selected(user_id, platform, native_meeting_id, meeting_id)
        if mid is None:
            return None
        m = self._meetings[mid]
        if m.get("status") not in ("idle", "scheduled"):
            return {"error": "conflict", "status": m.get("status")}
        data = m["data"]
        prev_status = m.get("status")
        prev_at = data.get("scheduled_at")
        new_at = scheduled_at if status == "scheduled" else None
        m["status"] = status
        if status == "scheduled":
            data["scheduled_at"] = new_at
        else:
            data.pop("scheduled_at", None)
        changed = (prev_status != status) or (prev_at != new_at)
        return {
            "id": mid,
            "user_id": user_id,
            "platform": platform,
            "native_id": native_meeting_id,
            "status": status,
            "scheduled_at": new_at,
            "changed": changed,
        }

    def _planned_row(self, mid) -> dict:
        m = self._meetings[mid]
        return {
            "id": mid,
            "user_id": m["user_id"],
            "platform": m["platform"],
            "native_meeting_id": m["native_meeting_id"],
            "constructed_meeting_url": m.get("constructed_meeting_url")
            or m["data"].get("constructed_meeting_url"),
            "status": m["status"],
            "bot_container_id": m.get("bot_container_id"),
            "start_time": m.get("start_time"),
            "end_time": m.get("end_time"),
            "data": m["data"],
            "shared": False,
            "created_at": m.get("created_at"),
            "updated_at": m.get("updated_at"),
        }

    def _dup_non_terminal(self, user_id, platform, native_meeting_id, exclude_id=None):
        """True when a NON-TERMINAL row already exists for (user, platform, native) — the fake's
        stand-in for the partial unique index + the adapter's dup check."""
        if native_meeting_id is None:
            return False
        return any(
            m["user_id"] == user_id and m["platform"] == platform
            and m["native_meeting_id"] == native_meeting_id
            and m["status"] not in ("completed", "failed")
            and mid != exclude_id
            for mid, m in self._meetings.items()
        )

    async def create_planned_meeting(self, user_id, *, platform, native_meeting_id,
                                     title=None, scheduled_at=None, meeting_url=None,
                                     workspace_id=None, auto_join=True, calendar_uid=None,
                                     calendar_source=None,
                                     workspace_source=None, attendees=None,
                                     auto_join_last_attempt=None,
                                     auto_join_error=None, auto_join_waiting=None,
                                     room_plan=None, upload=None):
        if self._dup_non_terminal(user_id, platform, native_meeting_id):
            return {"error": "duplicate"}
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
        if auto_join_waiting:
            data["auto_join_waiting"] = auto_join_waiting
        # A ROOM'S PLANNED CALL (rooms, F1): the room that owns it, its agenda page and the calendar
        # event that is its time's source of truth — data the owner's flows and the room read.
        for key, value in (room_plan or {}).items():
            if key in ROOM_PLAN_KEYS and value:
                data[key] = value
        if upload:
            data["upload"] = dict(upload)
        mid = self.seed_meeting(
            user_id=user_id, platform=platform, native_meeting_id=native_meeting_id,
            status="scheduled" if scheduled_at else "idle",
            start_time=None, data=data, constructed_meeting_url=meeting_url,
        )
        return self._planned_row(mid)

    async def attach_calendar_source(self, user_id, meeting_id, *, calendar_uid,
                                     calendar_sources=None):
        """Identity-only stamp on a row in ANY status — mirrors the adapter (live-row adoption)."""
        m = self._meetings.get(meeting_id)
        if m is None or not share_access.owns(m["user_id"], m.get("data"), user_id):
            return None
        data = m["data"]
        if calendar_uid:
            data["calendar_uid"] = calendar_uid
        if calendar_sources:
            data["calendar_sources"] = [dict(s) for s in calendar_sources]
            primary = calendar_sources[0]
            data["calendar_connection_id"] = primary.get("id")
            data["calendar_name"] = primary.get("name") or "Calendar"
        return self._planned_row(meeting_id)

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

    async def annotate_meeting(self, user_id, meeting_id, *, title=None, metadata=None, notes=None):
        """Caller-owned annotations on a row in ANY status — mirrors the adapter. No status check:
        nothing written here is read by the dispatch pipeline, so there is no FSM to fight."""
        m = self._meetings.get(meeting_id)
        if m is None or not share_access.owns(m["user_id"], m.get("data"), user_id):
            return None
        data = m["data"]
        # `title` lives in the data blob, NOT as a top-level field — mirrors the adapter and
        # update_planned_meeting. Writing it anywhere else persists nothing.
        if title is not None:
            cleaned = (title or "").strip()[:512]
            if cleaned:
                data["title"] = cleaned
            else:
                data.pop("title", None)
        if metadata is not None:
            # ALWAYS a merge — mirrors the adapter. No whole-object replace exists, so a caller
            # can never destroy a key it did not name.
            current = data.get("metadata")
            merged = dict(current) if isinstance(current, dict) else {}
            for k, v in metadata.items():
                if v is None:
                    merged.pop(k, None)   # explicit null deletes exactly one key
                else:
                    merged[k] = v
            # Bound the MERGED result, never the patch alone — mirrors the adapter. Checked
            # BEFORE anything is stored, so a refusal writes nothing at all.
            from vexa_meeting_api.meeting.record.projection import check_metadata_bounds
            reason = check_metadata_bounds(merged)
            if reason:
                return {"error": "metadata_too_large", "detail": reason}
            data["metadata"] = merged
        if notes is not None:
            if notes:
                data["notes"] = str(notes)[:200000]
            else:
                data.pop("notes", None)
        return self._planned_row(meeting_id)

    async def update_planned_meeting(self, user_id, meeting_id, updates):
        m = self._meetings.get(meeting_id)
        if m is None or not share_access.owns(m["user_id"], m.get("data"), user_id):
            return None
        if m["status"] not in ("idle", "scheduled"):
            return {"error": "conflict"}
        data = m["data"]
        if "native_meeting_id" in updates:
            new_platform = updates.get("platform") or m["platform"]
            new_native = updates["native_meeting_id"]
            if new_native is not None and self._dup_non_terminal(
                user_id, new_platform, new_native, exclude_id=meeting_id
            ):
                return {"error": "duplicate"}
            m["platform"] = new_platform
            m["native_meeting_id"] = new_native
        if "constructed_meeting_url" in updates:
            if updates["constructed_meeting_url"]:
                data["constructed_meeting_url"] = updates["constructed_meeting_url"]
                m["constructed_meeting_url"] = updates["constructed_meeting_url"]
            else:
                data.pop("constructed_meeting_url", None)
                m["constructed_meeting_url"] = None
        if "title" in updates:
            if updates["title"]:
                data["title"] = updates["title"]
            else:
                data.pop("title", None)
        if "scheduled_at" in updates:
            if updates["scheduled_at"]:
                data["scheduled_at"] = updates["scheduled_at"]
                m["status"] = "scheduled"
            else:
                data.pop("scheduled_at", None)
                m["status"] = "idle"
        if "workspace_id" in updates:
            if updates["workspace_id"]:
                data["workspace_id"] = updates["workspace_id"]
                data["workspace_source"] = "user"
                data.pop("workspace_unbound", None)
            else:
                data.pop("workspace_id", None)
                data.pop("workspace_source", None)
                if data.get("calendar_uid"):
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
        # A row that is given a link no longer waits for one.
        if "auto_join_waiting" in updates or updates.get("native_meeting_id"):
            if updates.get("auto_join_waiting"):
                data["auto_join_waiting"] = updates["auto_join_waiting"]
            else:
                data.pop("auto_join_waiting", None)
        if "auto_join" in updates:
            data["auto_join"] = bool(updates["auto_join"])
        if "auto_join_user_set" in updates:
            if updates["auto_join_user_set"]:
                data["auto_join_user_set"] = True
            else:
                data.pop("auto_join_user_set", None)
        # The sweep's stamps for ONE occurrence — calendar sync clears them when it moves the row to another.
        for key in ("auto_join_error", "auto_join_last_attempt", "auto_join_next_retry"):
            if key in updates:
                if updates[key]:
                    data[key] = updates[key]
                else:
                    data.pop(key, None)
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
        return self._planned_row(meeting_id)

    async def account_meetings(self, user_id):
        return [{"id": mid, "status": m["status"], "platform": m["platform"],
                 "native_meeting_id": m["native_meeting_id"],
                 "erased": bool((m.get("data") or {}).get(ACCOUNT_ERASED_FIELD))}
                for mid, m in sorted(self._meetings.items()) if m.get("user_id") == user_id]

    async def mark_account_erased(self, user_id, meeting_id):
        from datetime import datetime, timezone

        m = self._meetings.get(meeting_id)
        if m is not None and m.get("user_id") == user_id:
            m["data"] = {**(m.get("data") or {}),
                         ACCOUNT_ERASED_FIELD: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}

    async def delete_planned_meeting(self, user_id, meeting_id, *, account=False):
        m = self._meetings.get(meeting_id)
        if m is None or not share_access.deletable(m["user_id"], m.get("data"), user_id, account):
            return None
        if m["status"] not in ("idle", "scheduled"):
            return False
        del self._meetings[meeting_id]
        return True

    async def prepare_completed_artifact_deletion(
        self, user_id, meeting_id, *, account=False, check_recording=None
    ):
        from datetime import datetime, timezone

        m = self._meetings.get(meeting_id)
        if m is None or not share_access.deletable(m["user_id"], m.get("data"), user_id, account):
            return None
        if m["status"] not in ("completed", "failed"):
            return {"error": "conflict"}
        data = dict(m.get("data") or {})
        if check_recording is not None:
            for recording in data.get("recordings") or []:
                check_recording(recording)
        prior = data.get("artifact_deletion") or {}
        already_deleted = bool(prior and prior.get("state", "completed") == "completed")
        if not already_deleted:
            data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
                "pending", prior=prior,
                at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
            m["data"] = data
        return {
            "meeting_id": meeting_id,
            "recordings": list(data.get("recordings") or []),
            "already_deleted": already_deleted,
        }

    async def mark_delete_when_ended(self, user_id, meeting_id, *, check_recording=None):
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts.ports import DELETE_WHEN_ENDED_FIELD
        m = self._meetings.get(meeting_id)
        if m is None or not share_access.owns(m["user_id"], m.get("data"), user_id):
            return None
        if m["status"] in ("completed", "failed"):
            return {"terminal": True}
        data = dict(m.get("data") or {})
        if check_recording is not None:
            for recording in data.get("recordings") or []:
                check_recording(recording)
        data.setdefault(DELETE_WHEN_ENDED_FIELD, {
            "requested_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")})
        m["data"] = data
        return {"platform": m["platform"], "native_meeting_id": m["native_meeting_id"]}

    async def delete_when_ended_requested(self, user_id, meeting_id):
        from vexa_meeting_api.outputs.transcripts.ports import DELETE_WHEN_ENDED_FIELD
        m = self._meetings.get(meeting_id)
        return bool(m is not None and share_access.owns(m["user_id"], m.get("data"), user_id)
                    and (m.get("data") or {}).get(DELETE_WHEN_ENDED_FIELD))

    async def finalize_completed_artifact_deletion(self, user_id, meeting_id, *, account=False):
        from datetime import datetime, timezone

        m = self._meetings.get(meeting_id)
        if m is None or not share_access.deletable(m["user_id"], m.get("data"), user_id, account):
            return None
        if m["status"] not in ("completed", "failed"):
            return False
        m["segments"] = {}
        data = dict(m.get("data") or {})
        for key in ("recordings", "processed", "notes", "share_grants", "transcript_viewers", "transcription_run",
                    "retained_context"):
            data.pop(key, None)
        data[ARTIFACT_DELETION_FIELD] = deletion_stamp(
            "completed", at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
        m["data"] = data
        if self._redis is not None:
            from vexa_meeting_api.outputs.transcripts.ports import erased_meeting_cache_keys

            await self._redis.delete(*erased_meeting_cache_keys(meeting_id))
            await self._redis.srem("active_meetings", str(meeting_id))
        return True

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
            return
        segs = self._row_or_placeholder(meeting_id)["segments"]
        for sid in ids:
            segs.pop(sid, None)

    async def upsert_segments(self, meeting_id, segments) -> None:
        """The db-writer's durable sink (the dict stands in for the ``transcriptions`` table):
        upsert by ``segment_id`` — idempotent, a re-flush updates in place."""
        m = self._row_or_placeholder(meeting_id)
        for seg in segments:
            sid = seg.get("segment_id")
            if sid:
                m["segments"][sid] = dict(seg)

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
        }

    async def replace_transcript(self, meeting_id, run_id, segments, *, replaced, outcome) -> Optional[str]:
        m = self._meetings.get(int(meeting_id))
        if m is not None and (await self.speech_rows(meeting_id))["rows"] != replaced:
            return "changed"
        if not self._finish_transcription_run(meeting_id, run_id, state="done", segments=len(segments), **outcome):
            return "not_found"
        chat = {sid: s for sid, s in m["segments"].items() if s.get("source") == "chat"}
        m["segments"] = {**chat, **{s["segment_id"]: dict(s) for s in segments}}
        self._remember_withdrawn(meeting_id, [r["segment_id"] for r in replaced if r["segment_id"] not in m["segments"]])
        return None

    async def fail_transcription_run(self, meeting_id, run_id, reason) -> None:
        self._finish_transcription_run(meeting_id, run_id, state="failed", reason=reason)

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
        from vexa_meeting_api.outputs.transcripts.adapters import _decode_claimed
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
