"""POST /meetings/upload — a recording becomes a meeting (#1694).

The route and job tests stub ffprobe/ffmpeg (``audio.probe``/``audio.decode``) and the STT backend
(``httpx.MockTransport``). The real tools are exercised by the ffmpeg-gated test, the real SQL by
the Postgres-gated one (``MEETING_API_TEST_DATABASE_URL``, an empty database).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.transcripts import create_app
from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.upload import build_router
from vexa_meeting_api.outputs.upload import audio
from vexa_meeting_api.outputs.upload import router as upload_router

OWNER, STRANGER = {"x-user-id": "7"}, {"x-user-id": "8"}
SEGMENT = {"start": 0.5, "end": 2.0, "text": " hallo", "avg_logprob": -0.2, "no_speech_prob": 0.01}


def rig(monkeypatch, tmp_path, stt, *, seconds=65, backend=("http://stt:8000", "stt-token", None, True), **kw):
    monkeypatch.setenv("VEXA_FEATURES", "meeting_upload")
    monkeypatch.setattr(upload_router, "WORKDIR", tmp_path / "uploads")
    monkeypatch.setattr(upload_router, "MAX_IN_FLIGHT", 1)
    monkeypatch.setattr(audio, "probe", lambda path: float(seconds))

    def decode(source, target, max_sec):
        target.write_bytes(b"\0\0" * audio.SAMPLE_RATE * seconds)
        return float(seconds)

    monkeypatch.setattr(audio, "decode", decode)
    store, published, sent = InMemoryTranscriptStore(), [], []

    async def resolve(user_id):
        return backend

    async def publish(**frame):
        published.append(frame)

    def answer(request):
        sent.append(request)
        return stt(request)

    app = create_app(store, redis=None)
    app.include_router(build_router(store, resolve, publish,
                                    client=httpx.AsyncClient(transport=httpx.MockTransport(answer)), **kw))
    return TestClient(app), published, sent


def meetings(client):
    return client.get("/meetings", headers=OWNER).json()["meetings"]


def test_an_uploaded_recording_becomes_a_completed_meeting_with_its_transcript(monkeypatch, tmp_path):
    client, published, sent = rig(monkeypatch, tmp_path, lambda request: httpx.Response(
        200, json={"language": "nl", "segments": [SEGMENT]}))
    r = client.post("/meetings/upload?title=Call&language=nl&started_at=2026-12-01T10:00:00Z",
                    content=b"audio", headers=OWNER)
    assert r.status_code == 202, r.text
    assert (r.json()["platform"], r.json()["status"]) == ("upload", "idle")
    native = r.json()["native_meeting_id"]

    assert [str(q.url) for q in sent] == ["http://stt:8000/v1/audio/transcriptions"] * 3
    assert sent[0].headers["x-transcription-tier"] == "deferred"
    assert b'name="language"\r\n\r\nnl' in sent[0].content
    meeting = meetings(client)[0]
    assert (meeting["platform"], meeting["status"]) == ("upload", "completed")
    transcript = client.get(f"/transcripts/upload/{native}", headers=OWNER).json()
    assert [(s["start"], s["text"], s["language"], s.get("speaker")) for s in transcript["segments"]] == [
        (0.5, "hallo", "nl", None), (30.5, "hallo", "nl", None), (60.5, "hallo", "nl", None)]
    assert transcript["start_time"].startswith("2026-12-01T10:00:00")
    assert transcript["end_time"].startswith("2026-12-01T10:01:05")
    assert client.get(f"/transcripts/upload/{native}", headers=STRANGER).status_code == 404
    assert [f["status"] for f in published] == ["completed"]
    assert client.post("/meetings/upload", content=b"audio", headers=OWNER).status_code == 202   # slot freed


@pytest.mark.parametrize("break_it, fault", [
    ("stt", {"source": "stt", "kind": "refused", "status": 400}),
    ("decode", {"source": "upload", "kind": "internal"}),
    ("deadline", {"source": "upload", "kind": "timeout"}),
])
def test_a_failed_job_ends_the_meeting_failed_with_a_typed_fault(monkeypatch, tmp_path, break_it, fault):
    client, published, _ = rig(monkeypatch, tmp_path, lambda request: httpx.Response(400, json={"detail": "bad model"}))
    if break_it == "deadline":
        monkeypatch.setattr(upload_router, "DEADLINE_GRACE_SEC", -10 ** 6)
    if break_it == "decode":
        def decode(*args):
            raise RuntimeError("/tmp/a path nobody should read")
        monkeypatch.setattr(audio, "decode", decode)
    assert client.post("/meetings/upload", content=b"audio", headers=OWNER).status_code == 202
    meeting = meetings(client)[0]
    assert meeting["status"] == "failed"
    assert meeting["data"]["upload"]["fault"] == fault
    assert meeting["data"]["failure_reason"] == f"{fault['source']}: {fault['kind']}"
    assert [f["status"] for f in published] == ["failed"]
    assert client.post("/meetings/upload", content=b"audio", headers=OWNER).status_code == 202   # slot freed


@pytest.mark.parametrize("case, status", [
    ("switched off", 403), ("service authority", 403), ("no backend", 503), ("own backend", 409),
    ("busy", 429), ("slow client", 408), ("body over the cap", 413), ("not audio", 415), ("too long", 413),
])
def test_a_refused_upload_stores_nothing(monkeypatch, tmp_path, case, status):
    backend = {"no backend": (None, None, None, True),
               "own backend": ("https://stt.example", "t", None, False)}.get(case, ("http://stt:8000", "t", None, True))
    client, _, sent = rig(monkeypatch, tmp_path, lambda request: httpx.Response(500), backend=backend,
                          authority_configured=case == "service authority")
    if case == "switched off":
        monkeypatch.setenv("VEXA_FEATURES", "")
    if case == "busy":
        monkeypatch.setattr(upload_router, "MAX_IN_FLIGHT", 0)
    if case == "slow client":
        monkeypatch.setattr(upload_router, "RECEIVE_TIMEOUT_SEC", 0)
    if case == "body over the cap":
        monkeypatch.setattr(upload_router, "MAX_UPLOAD_BYTES", 10)
    if case == "not audio":
        monkeypatch.setattr(audio, "probe", lambda path: None)
    if case == "too long":
        monkeypatch.setattr(audio, "probe", lambda path: upload_router.MAX_DURATION_SEC + 1.0)
    body = iter([b"x" * 6, b"x" * 6])    # chunked: no Content-Length, as the gateway forwards it
    assert client.post("/meetings/upload", content=body, headers=OWNER).status_code == status
    assert meetings(client) == [] and sent == []
    assert not any(upload_router.WORKDIR.glob("*"))


def test_a_server_error_before_the_job_frees_the_upload_slot(monkeypatch, tmp_path):
    client, _, _ = rig(monkeypatch, tmp_path, lambda request: httpx.Response(200, json={"segments": [SEGMENT]}))
    with monkeypatch.context() as m:
        m.setattr(upload_router.tempfile, "mkdtemp", lambda **kw: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            client.post("/meetings/upload", content=b"audio", headers=OWNER)
    assert client.post("/meetings/upload", content=b"audio", headers=OWNER).status_code == 202


def test_the_names_given_with_an_upload_are_on_the_meeting(monkeypatch, tmp_path):
    client, _, _ = rig(monkeypatch, tmp_path, lambda request: httpx.Response(200, json={"segments": [SEGMENT]}))
    r = client.post("/meetings/upload", params={"participants": '["Ana", " Bo ", "Ana"]'}, content=b"audio", headers=OWNER)
    assert r.status_code == 202, r.text
    assert r.json()["data"]["participants"] == [{"name": "Ana"}, {"name": "Bo"}]
    path = f"/meetings/upload/{r.json()['native_meeting_id']}"
    assert meetings(client)[0]["data"]["participants"] == [{"name": "Ana"}, {"name": "Bo"}]
    who = client.get(f"{path}/participants", headers=OWNER).json()
    assert who["participants"] == [{"name": n, "email": None, "source": "upload"} for n in ("Ana", "Bo")]
    assert client.get(f"{path}/participants", headers=STRANGER).status_code == 404


async def test_deleting_the_meeting_erases_the_names_given_with_it():
    store = InMemoryTranscriptStore()
    row = await store.create_planned_meeting(7, platform="upload", native_meeting_id="up-1", auto_join=False,
                                             upload={"deadline": "2026-12-01T10:00:00+00:00"}, participants=["Ana"])
    await store.fail_upload(row["id"], {"source": "stt", "kind": "refused"})
    assert await store.finalize_completed_artifact_deletion(7, row["id"]) is True
    assert "participants" not in store._meetings[row["id"]]["data"]


@pytest.mark.parametrize("given", [
    "Ana, Bo", '"Ana"', '{"name": "Ana"}', '["Ana", 7]', '["Ana", " "]', '["A\\nB"]', "[" * 5000,
    json.dumps(["x" * 201]), json.dumps(["x"] * 101),
])
def test_a_malformed_list_of_names_is_refused(monkeypatch, tmp_path, given):
    client, _, sent = rig(monkeypatch, tmp_path, lambda request: httpx.Response(500))
    r = client.post("/meetings/upload", params={"participants": given}, content=b"audio", headers=OWNER)
    assert r.status_code == 422 and "participants" in r.text
    assert meetings(client) == [] and sent == []


async def test_an_upload_past_its_deadline_is_failed_as_interrupted():
    store, now = InMemoryTranscriptStore(), datetime.now(timezone.utc)
    late, due = [(await store.create_planned_meeting(
        7, platform="upload", native_meeting_id=f"up-{i}", auto_join=False,
        upload={"deadline": (now + timedelta(minutes=m)).isoformat()}))["id"] for i, m in ((1, -1), (2, 1))]
    assert [row["id"] for row in await store.fail_overdue_uploads(now)] == [late]
    assert store._meetings[late]["data"]["upload"]["fault"] == {"source": "upload", "kind": "interrupted"}
    assert store._meetings[due]["status"] == "idle"


async def test_a_word_cut_at_a_window_edge_is_sent_again_whole(tmp_path):
    pcm = tmp_path / "audio.pcm"
    pcm.write_bytes(b"\0\0" * audio.SAMPLE_RATE * 70)
    asked = []

    async def ask(window: bytes) -> list:
        n = len(window) / 2 / audio.SAMPLE_RATE
        asked.append(n)
        return [{"start": 0.0, "end": n / 2, "text": "first"}, {"start": n / 2, "end": n, "text": "second"}]

    segments = await audio.transcribe(pcm, ask)
    assert asked == [30, 30, 30, 25]
    assert [(s["start"], s["text"]) for s in segments] == [
        (0, "first"), (15, "first"), (30, "first"), (45, "first"), (57.5, "second")]


@pytest.mark.parametrize("got", [
    [],
    [{"start": 0.0, "end": 30.0, "text": "one long turn"}],
    [{"start": 0.0, "end": 2.0, "text": "early"}, {"start": 2.0, "end": 30.0, "text": "cut too early to carry"}],
])
async def test_a_window_with_nothing_to_carry_advances_whole(tmp_path, got):
    pcm = tmp_path / "audio.pcm"
    pcm.write_bytes(b"\0\0" * audio.SAMPLE_RATE * 45)
    asked = []

    async def ask(window: bytes) -> list:
        asked.append(len(window) / 2 / audio.SAMPLE_RATE)
        return got

    await audio.transcribe(pcm, ask)
    assert asked == [30, 15]


async def test_low_confidence_segments_are_dropped(tmp_path):
    pcm = tmp_path / "audio.pcm"
    pcm.write_bytes(b"\0\0" * audio.SAMPLE_RATE * 5)

    async def ask(window: bytes) -> list:
        return [SEGMENT, {**SEGMENT, "text": "Thanks for watching!", "no_speech_prob": 0.9, "avg_logprob": -1.2}]

    assert [s["text"] for s in await audio.transcribe(pcm, ask)] == [" hallo"]


async def test_a_busy_backend_is_waited_out_within_the_budget():
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    def ask_with(*answers):
        replies = iter(answers)
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: next(replies)))
        return audio.asker(client, "http://stt:8000", None, None, None, sleep=sleep)

    busy = [httpx.Response(503, headers={"Retry-After": s}) for s in ("7", "0")]
    window = b"\0\0" * audio.SAMPLE_RATE * 4
    assert await ask_with(*busy, httpx.Response(200, json={"text": "only text"}))(window) == [
        {"start": 0.0, "end": 4.0, "text": "only text", "language": None}]
    assert slept == [7.0, 1.0]
    with pytest.raises(audio.UploadFault, match="stt: unavailable"):
        await ask_with(*[httpx.Response(429)] * 100)(window)
    with pytest.raises(audio.UploadFault, match="stt: bad_answer"):
        await ask_with(httpx.Response(200, text="<html>maintenance</html>"))(window)


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg + ffprobe")
def test_ffmpeg_reads_audio_containers_and_nothing_else(tmp_path):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=3", "-ar", "44100", "-ac", "2",
                    str(tmp_path / "call.wav")], check=True)
    subprocess.run(f"ffmpeg -v error -i {tmp_path / 'call.wav'} -c:a libopus -f webm - > {tmp_path / 'note.webm'}",
                   shell=True, check=True)       # streamed: the container has no duration
    (tmp_path / "playlist").write_text(
        '<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static" '
        'mediaPresentationDuration="PT3S"><Period><AdaptationSet mimeType="audio/wav"><Representation '
        f'id="1" bandwidth="1"><BaseURL>file://{tmp_path / "call.wav"}</BaseURL></Representation>'
        '</AdaptationSet></Period></MPD>')
    (tmp_path / "minutes.txt").write_text("these are not the minutes")

    assert audio.probe(tmp_path / "call.wav") == 3.0
    assert audio.decode(tmp_path / "call.wav", tmp_path / "a.pcm", 1) == 2.0     # cut a second past the cap
    assert audio.probe(tmp_path / "note.webm") == 0.0
    assert audio.decode(tmp_path / "note.webm", tmp_path / "b.pcm", 60) == pytest.approx(3.0, abs=0.1)
    assert audio.probe(tmp_path / "playlist") is None
    assert audio.probe(tmp_path / "minutes.txt") is None


@pytest.mark.skipif(not os.getenv("MEETING_API_TEST_DATABASE_URL"), reason="set MEETING_API_TEST_DATABASE_URL")
async def test_the_sql_store_fails_only_uploads_waiting_for_their_transcript():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from vexa_meeting_api.outputs.transcripts.adapters import SqlAlchemyTranscriptStore
    from vexa_meeting_api.meeting.tables.models import Base

    from tests.postgres.test_bundle_export_import import _EVENT_TIME

    engine = create_async_engine(os.environ["MEETING_API_TEST_DATABASE_URL"])
    async with engine.begin() as conn:
        await conn.execute(text(_EVENT_TIME))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    try:
        store = SqlAlchemyTranscriptStore(async_sessionmaker(engine, expire_on_commit=False))
        now = datetime.now(timezone.utc)
        late, due, planned = [(await store.create_planned_meeting(
            7, platform=p, native_meeting_id=f"n-{i}", auto_join=False,
            upload={"deadline": (now + timedelta(minutes=m)).isoformat()} if p == "upload" else None))["id"]
            for i, (p, m) in enumerate((("upload", -1), ("upload", 1), ("google_meet", 0)))]
        assert [row["id"] for row in await store.fail_overdue_uploads(now)] == [late]
        assert await store.fail_upload(planned, {"source": "stt", "kind": "refused"}) is None
        failed = await store.fail_upload(due, {"source": "stt", "kind": "refused"})
        assert (failed["status"], failed["data"]["failure_reason"]) == ("failed", "stt: refused")
        assert await store.fail_upload(due, {"source": "stt", "kind": "refused"}) is None
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
        await engine.dispose()
