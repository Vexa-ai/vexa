"""A recording in which somebody was silenced takes no late chunk, and a master of its earlier chunks is not put back."""
from __future__ import annotations

import struct

import pytest

from vexa_meeting_api.outputs.recordings import SessionNotFound, upload_chunk
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.finalize import finalize_master

USER, MEETING, SESSION = 7, 1, "conn-abc"


def _wav() -> bytes:
    data = b"\x00" * 4
    fmt = struct.pack("<4sIHHIIHH", b"fmt ", 16, 1, 1, 16000, 32000, 2, 16)
    chunk = struct.pack("<4sI", b"data", len(data)) + data
    return struct.pack("<4sI4s", b"RIFF", 4 + len(fmt) + len(chunk), b"WAVE") + fmt + chunk


async def _recorded(storage=None):
    repo, storage = InMemoryRecordingRepo(), storage or InMemoryStorage()
    repo.seed(meeting_id=MEETING, user_id=USER, session_uid=SESSION, status="completed")
    done = await _chunk(repo, storage, 0)
    return repo, storage, done["recording_id"]


async def _chunk(repo, storage, seq, *, is_final=False):
    return await upload_chunk(repo, storage, token_meeting_id=MEETING, session_uid=SESSION, data=_wav(),
                              media_format="wav", chunk_seq=seq, is_final=is_final)


async def _silence(repo, storage) -> str:
    """What the silencing leaves: another file in the recording's place."""
    def put(recs):
        file = recs[0]["media_files"][0]
        key = file["storage_path"].rsplit("/", 1)[0] + "/silenced-1/master.wav"
        file = {**file, "storage_path": key, "chunk_count": 0, "assembled_chunk_count": 0}
        return [{**recs[0], "silenced_at": "2027-01-01T00:00:00Z", "media_files": [file]}], key

    key = await repo.mutate_recordings(MEETING, put)
    storage.blobs = {key: b"silenced"}
    return key


async def test_a_late_chunk_is_not_added_and_leaves_no_object():
    repo, storage, _ = await _recorded()
    key = await _silence(repo, storage)
    assert await _chunk(repo, storage, 1) == {"status": "pending"}
    with pytest.raises(SessionNotFound):
        await _chunk(repo, storage, 2, is_final=True)
    assert storage.blobs == {key: b"silenced"}
    assert (await repo.get_recordings(MEETING))[0]["media_files"][0]["storage_path"] == key


async def test_a_master_that_was_being_made_meanwhile_is_not_stamped_and_not_left():
    class SilencedMeanwhile(InMemoryStorage):
        key = None

        async def upload(self, key, data, *, content_type):
            if key.endswith("/master.wav"):
                self.key = await _silence(repo, self)
            await super().upload(key, data, content_type=content_type)

    storage = SilencedMeanwhile()
    repo, _, recording_id = await _recorded(storage)
    assert await finalize_master(repo, storage, meeting_id=MEETING, recording_id=recording_id) is None
    assert storage.blobs == {storage.key: b"silenced"}
