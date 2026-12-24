"""The recording.v1 upload goldens, posted to the real routes: what each field becomes.

The bot's tests hold what it posts to the same files, so a field renamed on either side fails one of the two.
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import mint_meeting_token
from vexa_meeting_api.outputs.recordings import build_router
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage

SECRET = "upload-goldens-key-0123456789abcdef0123456789"
USER, MEETING, SESSION = 7, 1, "conn-abc"
_REL = "meetings/bot/modules/recording/src/contracts/golden/uploads"
GOLDEN = next(p / _REL for p in Path(__file__).resolve().parents if (p / _REL).is_dir())
TAPES = sorted(p.stem for p in GOLDEN.glob("tape-*.json"))


def _golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


class _Api:
    def __init__(self):
        self.repo, self.storage = InMemoryRecordingRepo(), InMemoryStorage()
        self.repo.seed(meeting_id=MEETING, user_id=USER, session_uid=SESSION)
        app = FastAPI()
        app.include_router(build_router(self.repo, self.storage, token_secret=SECRET, tape_deleting=self.deleting))
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer " + mint_meeting_token(
            MEETING, USER, "google_meet", "abc", secret=SECRET, session_uid=SESSION)}

    @asynccontextmanager
    async def deleting(self, user_id, meeting_id):
        yield

    def post(self, upload, *, fields=True):
        file = upload["file"]
        r = self.client.post(upload["path"], headers=self.auth,
                             data={"metadata": json.dumps(upload["metadata"]), **(upload["fields"] if fields else {})},
                             files={"file": (file["filename"], file["body"].encode(), file["content_type"])})
        assert r.status_code == 200, r.text
        return r.json()

    async def media(self, kind):
        (recording,) = await self.repo.get_recordings(MEETING)
        return recording, next(m for m in recording["media_files"] if m["type"] == kind)


@pytest.mark.parametrize("fields", [True, False], ids=["as sent", "metadata alone"])
async def test_the_chunks_make_the_recording_they_describe(fields):
    api, first, last = _Api(), _golden("chunk"), _golden("chunk-final")
    api.post(first, fields=fields)
    recording, audio = await api.media("audio")
    meta = first["metadata"]
    assert recording["session_uid"] == meta["session_uid"] and recording["status"] == "in_progress"
    assert (audio["format"], audio["metadata"]["sample_rate"], audio["capture_started_at_ms"], audio["file_size_bytes"]) == (
        meta["format"], meta["sample_rate"], meta["capture_started_at_ms"], meta["file_size_bytes"])
    assert first["file"]["body"].encode() in api.storage.blobs.values()

    api.post(last, fields=fields)
    recording, audio = await api.media("audio")
    assert recording["status"] == "completed" and audio["chunk_count"] == 2
    assert recording["gaps"] == last["metadata"]["gaps"] and audio["parts"] == last["metadata"]["parts"]


async def test_a_screen_recordings_playlist_joins_the_recording():
    api, playlist = _Api(), _golden("hls-playlist")
    api.post(_golden("chunk"))
    api.post(playlist)
    _, hls = await api.media("hls")
    assert hls["is_final"] is playlist["metadata"]["is_final"]
    assert hls["capture_started_at_ms"] == playlist["metadata"]["capture_started_at_ms"]
    (key,) = [k for k in api.storage.blobs if k.endswith(playlist["metadata"]["name"])]
    assert api.storage.blobs[key] == playlist["file"]["body"].encode()


@pytest.mark.parametrize("name", TAPES)
async def test_a_tape_is_stored_apart_from_the_recording(name):
    api, tape = _Api(), _golden(name)
    receipt = api.post(tape)
    assert receipt["storage_path"].endswith("/" + tape["file"]["filename"])
    assert api.storage.blobs[receipt["storage_path"]] == tape["file"]["body"].encode()
    assert await api.repo.get_recordings(MEETING) == []


def test_the_last_word_closes_a_tape_sent_in_parts():
    api, word = _Api(), _golden("settle-tape")
    api.post(_golden("tape-captured-signal.0001"))
    assert any(key.endswith("/OPEN") for key in api.storage.blobs)
    assert api.client.post(word["path"], headers=api.auth, json=word["body"]).json() == {"status": "closed"}
    assert [key.rsplit("/", 1)[1] for key in api.storage.blobs] == ["captured-signal.0001.jsonl"]


def test_there_are_tapes_of_both_formats():
    assert {_golden(name)["metadata"]["media_format"] for name in TAPES} == {"jsonl", "txt"}
