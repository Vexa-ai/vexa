"""The whole app over the in-memory ports, with a meeting that has everything a person can read."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.machinery.read_log import ReadLog
from vexa_meeting_api.machinery.read_log.fakes import InMemoryReadRows
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.hls import upload_hls_file
from vexa_meeting_api.outputs.recordings.upload import upload_chunk
from vexa_meeting_api.schedule.calendar_sync.tests.test_sync import _SharedStore

OWNER, STRANGER = 7, 9
MEETING, OTHER = 101, 102
PLATFORM, NATIVE = "google_meet", "aaa-aaaa-aaa"
SAID, SPEAKER = "the budget is forty", "Ann Example"


class Roles:
    """``WorkspaceRoles`` from a dict ``{(user, workspace): role}``."""

    def __init__(self, held=None) -> None:
        self.held = held or {}

    async def role_of(self, user_id, workspace_id):
        role = self.held.get((user_id, workspace_id))
        if isinstance(role, Exception):
            raise role
        return role


class World:
    def __init__(self, *, enabled=True, strict=False, keep_days=None, roles=None, status="active", read_log=True,
                 playlist=True):
        store, repo = _SharedStore(), InMemoryMeetingRepo()
        for mid, native in ((MEETING, NATIVE), (OTHER, "bbb-bbbb-bbb")):
            store.seed_meeting(
                user_id=OWNER, platform=PLATFORM, native_meeting_id=native, meeting_id=mid, status=status,
                data={"title": "t", "workspace_id": "w1"}, segments=[{
                    "segment_id": f"s{mid}", "start": 0.0, "end": 1.0, "text": SAID, "speaker": SPEAKER,
                    "language": "en", "completed": True}])
            store._meetings[mid].update(id=mid, platform_specific_id=native)
        repo._meetings, repo._next_id = store._meetings, 10_000            # one table, two ports
        recordings, storage = InMemoryRecordingRepo(), InMemoryStorage()
        self.storage, self.recordings, self.meetings = storage, recordings, repo
        recordings.seed(meeting_id=MEETING, user_id=OWNER, session_uid="sess")
        self.recording = asyncio.run(self._recorded(recordings, storage, playlist))
        self.rows = InMemoryReadRows({MEETING: (OWNER, "w1"), OTHER: (OWNER, "w1")})
        self.log = ReadLog(self.rows, enabled=enabled, strict=strict, keep_days=keep_days)
        self.app = create_app(
            transcript_store=store, meeting_repo=repo, runtime=FakeRuntimeClient(), recording_repo=recordings,
            storage=storage, token_secret="s", open_callbacks=True, workspace_roles=roles or Roles(),
            read_log=self.log if read_log else None)
        self.client = TestClient(self.app)

    @staticmethod
    async def _recorded(repo, storage, playlist) -> int:
        sent = {"token_meeting_id": None, "session_uid": "sess"}
        made = await upload_chunk(repo, storage, **sent, data=b"AUDIO-BYTES", media_type="audio",
                                  media_format="webm", chunk_seq=0, is_final=True)
        if playlist:
            await upload_hls_file(repo, storage, **sent, name="init.mp4", data=b"INIT")
            await upload_hls_file(repo, storage, **sent, name="playlist.m3u8", data=b"#EXTM3U", is_final=True)
        return made["recording_id"]

    def ask(self, method, path, user=OWNER, headers=None, **rest):
        return self.client.request(method, path, headers={"x-user-id": str(user), **(headers or {})}, **rest)

    def written(self):
        return [(r["action"], r["reader_id"], r["meeting_id"], r["recording_id"]) for r in self.rows.stored]
