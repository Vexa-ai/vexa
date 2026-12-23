"""A bot's screen recording: HLS files stored beside the audio, served to who may read the recording."""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.doors.inbound.meeting_token import mint_meeting_token
from vexa_meeting_api.outputs.recordings import build_router
from vexa_meeting_api.outputs.recordings.deletion import delete_owned_recording
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.errors import RecordingNotStarted, SessionNotFound
from vexa_meeting_api.outputs.recordings.finalize import finalize_master
from vexa_meeting_api.outputs.recordings.hls import upload_hls_file
from vexa_meeting_api.outputs.recordings.upload import upload_chunk

SECRET = "test-token-secret"
USER, MEETING, SESSION = 7, 1, "conn-abc"
STARTED = 1_786_000_000_000


def _seeded(audio: bool = True):
    repo = InMemoryRecordingRepo()
    repo.seed(meeting_id=MEETING, user_id=USER, session_uid=SESSION)
    return repo, InMemoryStorage()


async def _audio(repo, storage, seq=0, final=False):
    return await upload_chunk(repo, storage, token_meeting_id=None, session_uid=SESSION, data=b"A",
                              media_type="audio", media_format="webm", chunk_seq=seq, is_final=final)


async def _hls(repo, storage, name, data=b"x", **kw):
    return await upload_hls_file(repo, storage, token_meeting_id=None, session_uid=SESSION, name=name, data=data, **kw)


def _client(repo, storage):
    app = FastAPI()
    app.include_router(build_router(repo, storage, token_secret=SECRET))
    return TestClient(app)


async def _recorded():
    repo, storage = _seeded()
    rid = (await _audio(repo, storage))["recording_id"]
    await _hls(repo, storage, "init.mp4", b"INIT")
    await _hls(repo, storage, "chunk-00000.m4s", b"CHUNK0")
    await _hls(repo, storage, "playlist.m3u8", b"#EXTM3U", is_final=True, capture_started_at_ms=STARTED)
    return repo, storage, rid


async def test_it_joins_the_audio_recording_and_changes_nothing_of_it():
    repo, storage, rid = await _recorded()
    (rec,) = await repo.get_recordings(MEETING)
    audio, hls = rec["media_files"]
    assert rec["id"] == rid and audio["type"] == "audio" and rec["status"] == "in_progress"
    assert (hls["type"], hls["format"], hls["is_final"], hls["capture_started_at_ms"]) == ("hls", "m3u8", True, STARTED)
    assert rec["playback_url"]["hls"] == f"/recordings/{rid}/hls/playlist.m3u8"
    # The audio goes on, completes the recording, and keeps the video's address.
    await _audio(repo, storage, seq=1, final=True)
    (rec,) = await repo.get_recordings(MEETING)
    assert rec["status"] == "completed" and rec["playback_url"]["hls"] and rec["playback_url"]["audio"]
    assert {m["type"] for m in rec["media_files"]} == {"audio", "hls"}


async def test_the_recording_is_the_audios_to_create():
    repo, storage = _seeded()
    with pytest.raises(RecordingNotStarted):
        await _hls(repo, storage, "init.mp4")
    assert storage.blobs == {} and await repo.get_recordings(MEETING) == []


async def test_it_is_served_to_its_owner_only():
    repo, storage, rid = await _recorded()
    client = _client(repo, storage)
    me, other = {"x-user-id": str(USER)}, {"x-user-id": "8"}
    playlist = client.get(f"/recordings/{rid}/hls/playlist.m3u8", headers=me)
    assert playlist.content == b"#EXTM3U"
    assert playlist.headers["content-type"].startswith("application/vnd.apple.mpegurl")
    assert client.get(f"/recordings/{rid}/hls/chunk-00000.m4s", headers=me).content == b"CHUNK0"
    assert client.get(f"/recordings/{rid}/hls/playlist.m3u8", headers=other).status_code == 404
    assert client.get(f"/recordings/{rid}/hls/playlist.m3u8").status_code == 401
    for name in ("chunk-00009.m4s", "..%2Finit.mp4", "x.mp4", "chunk-1.m4s"):
        assert client.get(f"/recordings/{rid}/hls/{name}", headers=me).status_code == 404


async def test_it_has_no_master():
    repo, storage, rid = await _recorded()
    assert await finalize_master(repo, storage, meeting_id=MEETING, recording_id=rid, media_type="hls") is None
    (rec,) = await repo.get_recordings(MEETING)
    hls = next(m for m in rec["media_files"] if m["type"] == "hls")
    r = _client(repo, storage).get(f"/recordings/{rid}/media/{hls['id']}/raw?type=hls", headers={"x-user-id": str(USER)})
    assert r.status_code == 404


async def test_an_upload_needs_the_sessions_own_token_and_a_known_name():
    repo, storage = _seeded()
    await _audio(repo, storage)
    client = _client(repo, storage)

    def post(name="init.mp4", session=SESSION, bound_to=SESSION, meeting=MEETING, headers=None):
        token = mint_meeting_token(meeting, USER, "google_meet", "abc", secret=SECRET, ttl_seconds=60, session_uid=bound_to)
        return client.post("/internal/recordings/hls", files={"file": ("f", b"DATA")},
                           data={"metadata": json.dumps({"session_uid": session, "name": name})},
                           headers={"Authorization": f"Bearer {token}"} if headers is None else headers).status_code

    assert post() == 200
    assert post(headers={}) == 401 and post(headers={"Authorization": "Bearer nope"}) == 401
    assert post(bound_to="another-session") == 401
    assert post(meeting=99) == 404
    for name in ("../../9/x.mp4", "a/init.mp4", "init.mp4\n", "", "master.webm"):
        assert post(name) == 422
    repo2, storage2 = _seeded()
    client = _client(repo2, storage2)
    assert post() == 409


async def test_deleting_the_recording_deletes_the_video_and_a_late_file_does_not_return():
    repo, storage, rid = await _recorded()
    await _audio(repo, storage, seq=1, final=True)
    repo._meetings[MEETING]["status"] = "completed"
    stored = list(storage.blobs)
    assert any("/hls/" in k for k in stored)
    await delete_owned_recording(repo, storage, user_id=USER, recording_id=rid)
    assert not [k for k in storage.blobs if "/hls/" in k]
    with pytest.raises((SessionNotFound, RecordingNotStarted)):
        await _hls(repo, storage, "chunk-00001.m4s")
    assert not [k for k in storage.blobs if "/hls/" in k]
