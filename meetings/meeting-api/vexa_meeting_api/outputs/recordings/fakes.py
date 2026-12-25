"""In-process fakes for the recordings ports — for this module's tests (drive the SAME shipped
``upload_chunk`` / ``finalize_master`` / ``build_router`` offline, no MinIO, no DB).

  * ``InMemoryStorage`` — a dict-backed ``Storage`` (key → bytes); ``list`` returns sorted keys
    under a prefix, so finalize gathers a recording's chunks deterministically.
  * ``InMemoryRecordingRepo`` — seeds meetings + sessions, holds ``meeting.data['recordings']`` in a
    dict, and serves the read/modify-write the upload flow uses.

NO production logic — they only stand in for object storage + Postgres so recordings run fully
in-process.
"""
from __future__ import annotations

from typing import Optional

from vexa_meeting_api.meeting.retention.fakes import InMemoryHoldCheck
from vexa_meeting_api.outputs.recordings.errors import MeetingErased, MeetingNotTerminal


class InMemoryStorage:
    """A dict-backed ``Storage`` (key → bytes)."""

    store = "s3"

    def __init__(self):
        self.blobs: dict[str, bytes] = {}
        self.content_types: dict[str, str] = {}
        # Object mtimes (epoch seconds). The budget janitor evicts oldest-first, so a fake that
        # cannot express age could not drive that decision at all. ``upload`` stamps a monotonically
        # increasing counter (upload order IS age order); ``touch`` sets one explicitly.
        self.mtimes: dict[str, float] = {}
        self._clock = 0.0
        self.deleted: list[str] = []

    async def upload(self, key: str, data, *, content_type: str) -> None:
        self.blobs[key] = data if isinstance(data, bytes) else data.read()
        self.content_types[key] = content_type
        self._clock += 1.0
        self.mtimes[key] = self._clock

    def touch(self, key: str, when: float) -> None:
        """Set an object's mtime (epoch seconds) so a test can order tapes by age explicitly."""
        self.mtimes[key] = when

    async def list(self, prefix: str) -> list[str]:
        return sorted(k for k in self.blobs if k.startswith(prefix))

    async def list_detailed(self, prefix: str) -> list[dict]:
        return [
            {"key": k, "size": len(self.blobs[k]), "last_modified": self.mtimes.get(k, 0.0)}
            for k in sorted(self.blobs)
            if k.startswith(prefix)
        ]

    async def delete(self, key: str) -> None:
        self.blobs.pop(key, None)
        self.content_types.pop(key, None)
        self.mtimes.pop(key, None)
        self.deleted.append(key)

    async def get(self, key: str) -> bytes:
        return self.blobs[key]

    async def size(self, key: str) -> int:
        return len(self.blobs[key])

    #: Piece size of ``open_range`` — small, so a test sees a window arrive in several pieces.
    PIECE_BYTES = 64 * 1024

    async def open_range(self, key: str, start: int, end: int):
        # INCLUSIVE [start, end]; a missing key raises KeyError now, like S3's NoSuchKey at GET.
        blob = self.blobs[key]
        piece = self.PIECE_BYTES

        async def pieces():
            for at in range(start, min(end, len(blob) - 1) + 1, piece):
                yield blob[at : min(at + piece, end + 1)]

        return pieces()

    async def exists(self, key: str) -> bool:
        return key in self.blobs


class InMemoryRecordingRepo(InMemoryHoldCheck):
    """A dict-backed ``RecordingRepo``. ``seed`` plants a meeting + its bot session."""

    def __init__(self):
        # meeting_id -> {user_id, recordings: [...]}; session_uid -> meeting_id
        self._meetings: dict[int, dict] = {}
        self._sessions: dict[str, int] = {}
        self._holds: list[dict] = []

    def seed(
        self, *, meeting_id: int, user_id: int, session_uid: str, status: str = "active",
        data: "dict | None" = None,
    ) -> None:
        self._meetings.setdefault(
            meeting_id, {"user_id": user_id, "status": status, "recordings": [], "data": {}}
        )
        if data is not None:
            self._meetings[meeting_id]["data"] = data
        self._sessions[session_uid] = meeting_id

    async def list_shared_recordings(self, user_id: int, member_workspaces=None, *,
                                     meeting_id=None) -> list[dict]:
        from vexa_meeting_api.outputs.recordings.shared_access import may_read_shared_recording

        out = []
        for mid, m in self._meetings.items():
            if meeting_id is not None and mid != meeting_id:
                continue
            if m.get("user_id") == user_id:
                continue
            if may_read_shared_recording(m.get("data") or {}, user_id, member_workspaces):
                out.extend({**r, "meeting_id": mid} for r in m.get("recordings", []))
        return out

    def erase(self, meeting_id: int, *, state: str = "completed") -> None:
        """Stamp the meeting the way a typed delete of its transcript and recordings does:
        ``pending`` while that delete runs, ``completed`` (recordings removed) once it is done."""
        from datetime import datetime, timezone

        from vexa_meeting_api.outputs.transcripts.ports import ARTIFACT_DELETION_FIELD, deletion_stamp

        meeting = self._meetings[meeting_id]
        meeting[ARTIFACT_DELETION_FIELD] = deletion_stamp(
            state, at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            prior=meeting.get(ARTIFACT_DELETION_FIELD),
        )
        if state == "completed":
            meeting["recordings"] = []

    def _erased(self, meeting_id) -> bool:
        from vexa_meeting_api.outputs.transcripts.ports import meeting_is_erased

        return meeting_is_erased(self._meetings.get(meeting_id))

    async def find_session(self, session_uid: str) -> Optional[dict]:
        # The production rule (``sql.upload_session``): no session on an erased meeting.
        mid = self._sessions.get(session_uid)
        if mid is None or self._erased(mid):
            return None
        return {"meeting_id": mid, "session_uid": session_uid}

    async def get_recordings(self, meeting_id: int) -> list[dict]:
        return list(self._meetings.get(meeting_id, {}).get("recordings", []))

    async def mutate_recordings(self, meeting_id: int, mutator, *, by_bot: bool = False, deleting: bool = False):
        # Read the LIVE list, apply, write back — synchronously (no await), so it is atomic within the
        # event loop (mirrors the SQL adapter's row-locked read→modify→write; G3).
        # An erased meeting refuses the write before the mutator runs (``MeetingErased``), as the SQL
        # adapter decides under its row lock.
        self._meetings.setdefault(meeting_id, {"user_id": None, "recordings": []})
        if self._erased(meeting_id):
            raise MeetingErased(meeting_id)
        recordings = list(self._meetings[meeting_id].get("recordings", []))
        new_recordings, result = mutator(recordings)
        from vexa_meeting_api.outputs.recordings.record import settle_deleted_sessions

        settle_deleted_sessions(self._meetings[meeting_id], recordings, list(new_recordings),
                                by_bot=by_bot, deleting=deleting)
        self._meetings[meeting_id]["recordings"] = list(new_recordings)
        return result

    async def owner_of(self, meeting_id: int) -> Optional[int]:
        return self._meetings.get(meeting_id, {}).get("user_id")

    async def meeting_ended(self, meeting_id: int) -> bool:
        from vexa_meeting_api.outputs.recordings.record import ENDED_STATUSES

        return self._meetings.get(meeting_id, {}).get("status") in ENDED_STATUSES

    async def how_it_ended(self, session_uid: str) -> Optional[dict]:
        mid = self._sessions.get(session_uid)
        meeting = self._meetings.get(mid)
        newest = [s for s, m in self._sessions.items() if m == mid][-1:]
        if (meeting is None or newest != [session_uid] or self._erased(mid)
                or meeting["status"] not in ("completed", "failed")):
            return None
        return {"status": meeting["status"], "data": meeting["data"], "words": bool(meeting["data"].get("words"))}

    async def prepare_recording_deletion(self, user_id: int, recording_id: int) -> Optional[dict]:
        for meeting_id, meeting in self._meetings.items():
            if meeting.get("user_id") != user_id:
                continue
            recording = next(
                (r for r in meeting.get("recordings", []) if r.get("id") == recording_id), None
            )
            if recording is None:
                continue
            if meeting.get("status") not in ("completed", "failed"):
                raise MeetingNotTerminal()
            self._assert_not_held(user_id, meeting_id)
            prepared = {**recording, "deletion_pending": True, "meeting_id": meeting_id}
            meeting["recordings"] = [
                prepared if r.get("id") == recording_id else r
                for r in meeting.get("recordings", [])
            ]
            return prepared
        return None

    async def recording_holders(self, recording_id: int) -> list[dict]:
        return [{"meeting_id": mid, "user_id": m.get("user_id"), "recording": r}
                for mid, m in self._meetings.items() for r in m.get("recordings", []) if r.get("id") == recording_id]

    async def list_meeting_recordings(self, user_id: int) -> list[dict]:
        out: list[dict] = []
        for mid, m in self._meetings.items():
            if m.get("user_id") == user_id:
                for r in m.get("recordings", []):
                    out.append({**r, "meeting_id": mid})
        return out
