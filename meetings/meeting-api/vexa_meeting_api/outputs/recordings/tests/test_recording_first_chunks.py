"""Chunks of one bot session land under one recording, however their first uploads interleave."""
from __future__ import annotations

import asyncio

from vexa_meeting_api.outputs.recordings.tests.test_upload_finalize import MEETING_ID, SESSION_UID, _counting_wav, _seeded, _YieldingStorage

from vexa_meeting_api.outputs.recordings.codec import build_recording_master
from vexa_meeting_api.outputs.recordings import finalize_master, upload_chunk


async def test_first_chunks_that_arrive_together_share_the_recordings_prefix():
    """A bot that records video uploads chunk 0 of `audio` and of `video` at the same moment. An
    object stored outside the recording the row keeps is lost to it: a master would be assembled
    without its chunk 0, which carries the container header."""
    repo, _ = _seeded()
    storage = _YieldingStorage()

    async def chunk(seq, value, media_type="audio", final=False):
        return await upload_chunk(repo, storage, token_meeting_id=MEETING_ID, session_uid=SESSION_UID,
                                  data=_counting_wav(value), media_type=media_type, media_format="wav",
                                  chunk_seq=seq, is_final=final)

    await asyncio.gather(*(chunk(0, i, kind) for i, kind in enumerate(("audio", "video"))))
    await chunk(1, 9, final=True)

    (recording,) = await repo.get_recordings(MEETING_ID)
    assert {f["type"] for f in recording["media_files"]} == {"audio", "video"}
    keys = await storage.list("recordings/")
    assert len(keys) == 3 and all(f"/{recording['id']}/" in k for k in keys), keys

    master = await finalize_master(repo, storage, meeting_id=MEETING_ID, recording_id=recording["id"])
    assert await storage.get(master) == build_recording_master([_counting_wav(0), _counting_wav(9)], "wav")


async def test_two_sessions_of_a_meeting_keep_two_recordings():
    repo, storage = _seeded()
    repo.seed(meeting_id=MEETING_ID, user_id=7, session_uid="conn-second")
    ids = set()
    for session in (SESSION_UID, "conn-second"):
        done = await upload_chunk(repo, storage, token_meeting_id=MEETING_ID, session_uid=session,
                                  data=_counting_wav(1), media_format="wav", chunk_seq=0, is_final=True)
        ids.add(done["recording_id"])
        assert 100_000_000_000 <= done["recording_id"] < 1_000_000_000_000
    assert len(ids) == 2
