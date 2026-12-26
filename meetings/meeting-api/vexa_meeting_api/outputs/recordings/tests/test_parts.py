"""A recording whose recorder was restarted: what the record says, and the master made from its parts."""
import json
import shutil
import subprocess

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.bots.spawn import mint_meeting_token
from vexa_meeting_api.outputs.recordings import build_router, finalize, finalize_master, upload_chunk
from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
from vexa_meeting_api.outputs.recordings.record import valid_gaps, valid_parts
from vexa_meeting_api.outputs.recordings.media_metadata import MediaMetadataFault, join_webm_parts, seekable_webm

SECRET = "test-admin-token"
USER, MEETING, SESSION = 7, 1, "conn-parts"
T = 1_791_460_000_000
PARTS = [{"chunk_seq": 0, "started_at_ms": T}, {"chunk_seq": 2, "started_at_ms": T + 5000}]
GAPS = [{"start_ms": 2000, "end_ms": 5000, "reason": "audio_context_error"}]

needs_ffmpeg = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="Requires ffmpeg + ffprobe; also run inside the shipped meeting-api image")


def _seeded():
    repo = InMemoryRecordingRepo()
    repo.seed(meeting_id=MEETING, user_id=USER, session_uid=SESSION)
    return repo, InMemoryStorage()


async def _send(repo, storage, seq, data, *, final=False, **meta):
    return await upload_chunk(
        repo, storage, token_meeting_id=MEETING, session_uid=SESSION, data=data, media_format="webm",
        chunk_seq=seq, is_final=final, capture_started_at_ms=T, **meta)


def _tone(seconds: float, hz: int = 440) -> bytes:
    """A live-style webm: unknown length, clock from zero, as MediaRecorder writes it."""
    return subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=48000:duration={seconds}",
         "-c:a", "libopus", "-f", "webm", "-live", "1", "pipe:1"], check=True, stdout=subprocess.PIPE).stdout


def _loud_seconds(webm: bytes) -> list:
    """Whether each whole second of the audio carries sound."""
    pcm = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", "pipe:0", "-f", "s16le", "-ac", "1", "-ar", "8000", "pipe:1"],
        input=webm, check=True, stdout=subprocess.PIPE).stdout
    samples = memoryview(pcm).cast("h")
    # The middle of each second: encoder edges at a boundary are not the point.
    return [max(abs(x) for x in samples[i * 8000 + 2000:i * 8000 + 6000]) > 500 for i in range(len(samples) // 8000)]


def test_the_upload_route_puts_gaps_on_the_record_and_in_the_list():
    repo, storage = _seeded()
    app = FastAPI()
    app.include_router(build_router(repo, storage, token_secret=SECRET))
    client = TestClient(app)
    token = mint_meeting_token(MEETING, USER, "google_meet", "abc", secret=SECRET, session_uid=SESSION)

    def send(seq, final, **meta):
        r = client.post(
            "/internal/recordings/upload", headers={"Authorization": f"Bearer {token}"},
            files={"file": ("c.webm", b"" if final else b"\x1a\x45\xdf\xa3x", "audio/webm")},
            data={"metadata": json.dumps({"session_uid": SESSION, "format": "webm", "chunk_seq": seq,
                                          "is_final": final, "capture_started_at_ms": T, **meta})})
        assert r.status_code == 200, r.text

    def listed():
        return client.get("/recordings", headers={"x-user-id": str(USER)}).json()["recordings"][0]

    send(0, False)
    assert "incomplete" not in listed() and "gaps" not in listed()
    send(2, False, parts=PARTS, gaps=GAPS)
    send(3, True)                       # a later upload without the lists takes nothing back
    assert listed()["incomplete"] is True and listed()["gaps"] == GAPS
    detail = client.get(f"/recordings/{listed()['id']}", headers={"x-user-id": str(USER)}).json()
    assert detail["incomplete"] is True and detail["media_files"][0]["parts"] == PARTS


@pytest.mark.parametrize("gaps", [
    None, "x", {}, [None], [{"start_ms": 5, "end_ms": 5}], [{"start_ms": -1, "end_ms": 5}],
    [{"start_ms": True, "end_ms": 5}], [{"start_ms": 0, "end_ms": float("inf")}], [{"start_ms": 0, "end_ms": 10**12}],
    [{"start_ms": 0, "end_ms": 10**400}]])
def test_malformed_gaps_are_ignored(gaps):
    assert valid_gaps(gaps) == []


def test_a_gap_reason_is_a_short_word():
    assert valid_gaps([{"start_ms": 0, "end_ms": 9, "reason": "<b>x</b>"}])[0]["reason"] == "unknown"


@pytest.mark.parametrize("parts", [
    None, {}, [None], [{"chunk_seq": 0}], [{"chunk_seq": "0", "started_at_ms": T}],
    [PARTS[1], PARTS[0]], [PARTS[0], {"chunk_seq": 2, "started_at_ms": T - 1}],
    [PARTS[0], {"chunk_seq": 2, "started_at_ms": T + 10**10}]])
def test_malformed_parts_are_ignored_whole(parts):
    assert valid_parts(parts) == []


def test_parts_far_from_the_recordings_start_are_ignored():
    assert valid_parts(PARTS, T) == PARTS
    assert valid_parts(PARTS, T - 3 * 86_400_000) == []


async def test_a_part_that_can_be_read_later_is_no_longer_reported(monkeypatch):
    repo, storage = _seeded()
    lost = [{"start_ms": 5000, "end_ms": 6000, "reason": "part_unreadable"}]
    monkeypatch.setattr(finalize, "join_webm_parts", lambda parts: (b"master", 9.0, lost if len(parts[-1][0]) < 4 else []))
    for seq, data in enumerate((b"a0", b"a1", b"b2")):
        receipt = await _send(repo, storage, seq, data, **({"parts": PARTS} if seq >= 2 else {}))
    await finalize_master(repo, storage, meeting_id=MEETING, recording_id=receipt["recording_id"])
    assert (await repo.get_recordings(MEETING))[0]["gaps"] == lost
    await _send(repo, storage, 3, b"b3", final=True, parts=PARTS)
    await finalize_master(repo, storage, meeting_id=MEETING, recording_id=receipt["recording_id"])
    rec = (await repo.get_recordings(MEETING))[0]
    assert "gaps" not in rec and "incomplete" not in rec


async def test_a_recording_in_one_piece_is_still_a_plain_concatenation(monkeypatch):
    repo, storage = _seeded()
    seen = []
    monkeypatch.setattr(finalize, "seekable_webm", lambda data: (seen.append(data), (data, 1.0))[1])
    monkeypatch.setattr(finalize, "join_webm_parts", lambda parts: pytest.fail("one piece needs no join"))
    await _send(repo, storage, 0, b"\x1a\x45\xdf\xa3a")
    receipt = await _send(repo, storage, 1, b"b", final=True)
    await finalize_master(repo, storage, meeting_id=MEETING, recording_id=receipt["recording_id"])
    assert seen == [b"\x1a\x45\xdf\xa3ab"]


async def test_chunks_are_grouped_by_part_and_an_unreadable_part_is_reported(monkeypatch):
    repo, storage = _seeded()
    seen = []
    lost = {"start_ms": 5000, "end_ms": 6000, "reason": "part_unreadable"}
    monkeypatch.setattr(finalize, "join_webm_parts", lambda parts: (seen.append(parts), (b"master", 9.0, [lost]))[1])
    for seq, data in enumerate((b"a0", b"a1", b"b2", b"b3")):
        await _send(repo, storage, seq, data, **({"parts": PARTS, "gaps": GAPS} if seq >= 2 else {}))
    receipt = await _send(repo, storage, 4, b"", final=True, parts=PARTS, gaps=GAPS)
    for _ in range(2):                  # reading it again reports the same thing once
        await finalize_master(repo, storage, meeting_id=MEETING, recording_id=receipt["recording_id"])
    assert seen == [[(b"a0a1", 0.0), (b"b2b3", 5.0)]]
    rec = (await repo.get_recordings(MEETING))[0]
    assert rec["incomplete"] is True and rec["gaps"] == GAPS + [lost]
    assert rec["media_files"][0]["duration_seconds"] == 9.0


@needs_ffmpeg
async def test_the_master_keeps_the_meetings_timeline_across_a_restart():
    repo, storage = _seeded()
    first, second = _tone(2), _tone(3.5, 880)
    await _send(repo, storage, 0, first[:900])
    await _send(repo, storage, 1, first[900:])
    await _send(repo, storage, 2, second[:900], parts=PARTS, gaps=GAPS)
    await _send(repo, storage, 3, second[900:], parts=PARTS, gaps=GAPS)
    receipt = await _send(repo, storage, 4, b"", final=True, parts=PARTS, gaps=GAPS)
    key = await finalize_master(repo, storage, meeting_id=MEETING, recording_id=receipt["recording_id"])
    assert _loud_seconds(await storage.get(key))[:8] == [True, True, False, False, False, True, True, True]
    media = (await repo.get_recordings(MEETING))[0]["media_files"][0]
    assert media["duration_seconds"] == pytest.approx(8.5, abs=0.1)


@needs_ffmpeg
def test_a_recording_whose_first_part_never_arrived_starts_with_silence():
    body, duration, unreadable = join_webm_parts([(_tone(1.5), 2.0)])
    assert _loud_seconds(body)[:3] == [False, False, True] and duration == pytest.approx(3.5, abs=0.1) and not unreadable


@needs_ffmpeg
def test_an_unreadable_part_does_not_lose_the_others():
    body, _, unreadable = join_webm_parts([(_tone(1), 0.0), (b"no container", 1.0), (_tone(1.5), 3.0)])
    assert _loud_seconds(body)[:4] == [True, False, False, True]
    assert unreadable == [{"start_ms": 1000, "end_ms": 3000, "reason": "part_unreadable"}]
    with pytest.raises(MediaMetadataFault):
        join_webm_parts([(b"no container", 0.0)])


@needs_ffmpeg
def test_a_part_in_another_format():
    """A part in another format is left out and reported."""
    wav = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-f", "wav", "pipe:1"],
                         check=True, stdout=subprocess.PIPE).stdout
    with pytest.raises(MediaMetadataFault):
        seekable_webm(wav)
    body, _, unreadable = join_webm_parts([(_tone(1), 0.0), (wav, 1.0), (_tone(1.5), 3.0)])
    assert _loud_seconds(body)[:4] == [True, False, False, True]
    assert unreadable == [{"start_ms": 1000, "end_ms": 3000, "reason": "part_unreadable"}]
