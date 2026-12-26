"""Transcription of a finished meeting from its recording (``vexa_meeting_api.outputs.transcribe``).

Each fixture is an answer a real backend gave (#355), and each test names what must come of it: a
refused model reaches the caller as the provider's error code, an answer without ``segments`` is a
failure and not an empty transcript, a language named in full is stored as its code, a busy backend is
waited for, and only the owner of a finished meeting may run it, once.
"""
from __future__ import annotations

import io
import json
import shutil
import wave
from pathlib import Path

import httpx
import pytest

from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore
from vexa_meeting_api.outputs.transcribe import (
    HttpSttTranscriber, TranscribeFault, transcribe_meeting, transcriber_for,
)

# --- fixtures, verbatim from the #355 report --------------------------------------------

# Defect 1: Groq's exact 404 body for the wrong model id ``large-v3-turbo`` (the correct
# id is ``whisper-large-v3-turbo``). 0.10 collapsed this into HTTPException 502
# "Transcription service error: 404" and the user saw a generic gateway error.
GROQ_MODEL_NOT_FOUND = {
    "error": {
        "message": "The model `large-v3-turbo` does not exist or you do not have access to it.",
        "type": "invalid_request_error",
        "code": "model_not_found",
    }
}

# Defect 2: with response_format omitted, Groq's /audio/transcriptions defaults to the
# plain ``json`` format: a top-level text and NO segments key. 0.10 read
# ``tx_result.get("segments", [])`` and silently stored nothing.
DEFAULT_JSON_NO_SEGMENTS = {"text": "Deferred transcription of a real meeting."}

# Defect 3: Groq names the language in full. 0.10 stored it verbatim; every deferred
# segment then failed the read-side ISO validator and was dropped from the transcript.
VERBOSE_JSON_LANGUAGE_ENGLISH = {
    "text": " Hello everyone. Let's get started.",
    "language": "English",
    "duration": 8.2,
    "segments": [
        {
            "id": 0, "seek": 0, "start": 0.0, "end": 3.4, "text": " Hello everyone.",
            "tokens": [], "temperature": 0.0, "avg_logprob": -0.21,
            "compression_ratio": 1.08, "no_speech_prob": 0.01,
        },
        {
            "id": 1, "seek": 340, "start": 3.4, "end": 8.2, "text": " Let's get started.",
            "tokens": [], "temperature": 0.0, "avg_logprob": -0.18,
            "compression_ratio": 1.11, "no_speech_prob": 0.02,
        },
    ],
}

WAV = b"RIFF\x24\x00\x00\x00WAVEfmt "  # raw master bytes; content is opaque to the module


# --- harness ----------------------------------------------------------------------------

MASTERS_DECODED: list = []


async def one_second(master, target):
    """Stands in for ffmpeg: any master is one second of silence, one window."""
    MASTERS_DECODED.append(master)
    target.write_bytes(b"\0" * 32000)


def make_stt(handler, model="whisper-large-v3-turbo"):
    """The prod STT adapter over httpx.MockTransport (the house pattern for HTTP seams)."""
    return HttpSttTranscriber(
        base_url="http://stt.test",
        token="test-stt-token",
        model=model,
        transport=httpx.MockTransport(handler),
        decode=one_second,
    )


def seeded_store(**kw):
    store = InMemoryTranscriptStore()
    mid = store.seed_meeting(
        user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij",
        status="completed", **kw,
    )
    return store, mid


async def resolve_master(meeting_id):
    """The recordings-seam stub: a finalized master exists for the meeting."""
    return WAV


async def run(store, mid, stt, *, user_id=7, resolver=resolve_master, language=None):
    return await transcribe_meeting(
        store=store, stt=stt, resolve_master=resolver,
        user_id=user_id, meeting_id=mid, language=language,
    )


# --- provider rejection is a typed fault, carried loudly ----------------------

async def test_groq_model_not_found_is_a_typed_fault_not_a_generic_502():
    def handler(request):
        return httpx.Response(404, json=GROQ_MODEL_NOT_FOUND)

    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(handler, model="large-v3-turbo"))

    fault = ei.value
    assert fault.kind == "provider_rejected"
    assert fault.status == 404
    assert fault.provider_code == "model_not_found"
    # The caller sees why, not 0.10's "Transcription service error: 404".
    assert fault.detail == "the transcription backend answered 404 (model_not_found)"

    doc = await store.get_transcript_by_id(7, mid)
    assert doc["segments"] == []  # nothing stored on a rejected run


# --- a segments-less body is loud, never a silent zero-row success ------------

async def test_missing_segments_key_is_loud_not_a_silent_empty():
    # NOTE: a genuine verbose_json ``"segments": []`` (silent audio) is NOT this fault;
    # the defect is the ABSENT key, meaning response_format was not honored.
    def handler(request):
        return httpx.Response(200, json=DEFAULT_JSON_NO_SEGMENTS)

    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(handler))

    fault = ei.value
    assert fault.kind == "no_segments"
    assert "verbose_json" in str(fault)  # the fault names the response_format contract

    doc = await store.get_transcript_by_id(7, mid)
    assert doc["segments"] == []


# --- language normalized to ISO-639-1 at storage time --------------------

async def test_language_english_is_normalized_to_iso_at_storage():
    def handler(request):
        return httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)

    store, mid = seeded_store()
    result = await run(store, mid, make_stt(handler))

    assert result["meeting_id"] == mid
    assert result["segments_stored"] == 2
    assert result["language"] == "en"

    doc = await store.get_transcript_by_id(7, mid)
    segs = sorted(doc["segments"], key=lambda s: s["start"])
    assert len(segs) == 2
    assert [s["language"] for s in segs] == ["en", "en"]  # never "English" in a row
    assert segs[0]["text"].strip() == "Hello everyone."
    assert segs[1]["text"].strip() == "Let's get started."
    assert (segs[0]["start"], segs[0]["end"]) == (0.0, 3.4)
    assert (segs[1]["start"], segs[1]["end"]) == (3.4, 8.2)
    # Distinct, truthy segment ids: the collector upsert drops id-less rows silently.
    assert len({s["segment_id"] for s in segs}) == 2


@pytest.mark.parametrize("value,code", [
    ("English", "en"), (" en ", "en"), ("Haitian Creole", "ht"), ("yue", "yue"),
    ("xx", None), ("Klingon", None), ("", None), (None, None), (7, None),
])
def test_only_a_language_of_the_catalog_is_stored(value, code):
    from vexa_meeting_api.outputs.transcribe import normalize_language

    assert normalize_language(value) == code


async def test_a_segment_that_cannot_be_placed_is_left_out():
    segments = [
        {"start": 0.0, "end": 1.0, "text": " Kept."},
        {"start": None, "end": 1.0, "text": "no start"},
        {"start": 1.0, "text": "no end"},
        {"start": 3.0, "end": 2.0, "text": "ends before it starts"},
        {"start": 2.0, "end": "nan", "text": "not a time"},
        {"start": 2.0, "end": 3.0, "text": None},
        "not a segment",
        {"start": "4.0", "end": "5.0", "text": " Kept too."},
    ]

    def handler(request):
        return httpx.Response(200, json={"language": "en", "segments": segments})

    store, mid = seeded_store()
    assert (await run(store, mid, make_stt(handler)))["segments_stored"] == 2
    doc = await store.get_transcript_by_id(7, mid)
    assert [(s["start"], s["text"].strip()) for s in doc["segments"]] == [(0.0, "Kept."), (4.0, "Kept too.")]


async def test_segments_that_are_not_a_list_are_a_failure():
    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(200, json={"segments": None})))
    assert ei.value.kind == "no_segments"


# --- the outbound request: the #355 root causes, pinned at the wire ---------------------

async def test_request_carries_model_verbose_json_and_deferred_tier():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)

    store, mid = seeded_store()
    await run(store, mid, make_stt(handler), language="en")

    (req,) = seen
    # Bare base URL gets the OpenAI-compatible path appended (probe_url, the one rule the
    # TS client and the settings check already share).
    assert req.url.path == "/v1/audio/transcriptions"
    assert req.headers.get("authorization") == "Bearer test-stt-token"
    # The tier travels as a HEADER (bundled service's alias): a strict remote provider
    # 400s unknown multipart fields but ignores unknown headers.
    assert req.headers.get("x-transcription-tier") == "deferred"

    body = req.read()
    assert b'name="file"' in body
    assert b'name="model"\r\n\r\nwhisper-large-v3-turbo' in body      # the served model, never a default
    assert b'name="response_format"\r\n\r\nverbose_json' in body      # or the answer has no segments
    assert b'name="transcription_tier"' not in body                   # never a form field
    assert b'name="language"\r\n\r\nen' in body                       # caller hint forwarded


# --- deferred tier backpressure: 503 + Retry-After is looped, not fatal -----------------

async def test_busy_503_is_retried_per_retry_after():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(
                503, headers={"Retry-After": "0"},
                json={"detail": "Service busy handling maximum concurrent requests"},
            )
        return httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)

    store, mid = seeded_store()
    result = await run(store, mid, make_stt(handler))

    assert len(calls) == 2
    assert result["segments_stored"] == 2


async def test_a_rate_limit_is_waited_out_not_fatal():
    """A recording goes as many requests, so a backend's 429 is waited for as its 503 is."""
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": "rate_limit_exceeded"}})
        return httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)

    store, mid = seeded_store()
    result = await run(store, mid, make_stt(handler))

    assert len(calls) == 2
    assert result["segments_stored"] == 2


# --- prepared edges: absent master, ownership, and a second run ---------------

async def test_absent_master_is_a_no_recording_fault_not_a_500():
    async def no_master(meeting_id):
        return None  # finalize_master's None: recording disabled or nothing to finalize

    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)), resolver=no_master)
    assert ei.value.kind == "no_recording"


async def test_storage_read_failure_is_a_typed_unavailable_not_a_500():
    from vexa_meeting_api.outputs.transcribe import master_audio_resolver

    class OneRecordingRepo:
        async def get_recordings(self, meeting_id):
            return [{"id": 1, "media_files": [{"type": "audio"}]}]

    class BrokenStorage:
        async def exists(self, key):
            raise RuntimeError("S3 unreachable")

        async def get(self, key):
            raise RuntimeError("S3 unreachable")

        async def list(self, prefix):
            raise RuntimeError("S3 unreachable")

    resolver = master_audio_resolver(OneRecordingRepo(), BrokenStorage())
    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)), resolver=resolver)
    assert ei.value.kind == "unavailable"


async def test_foreign_meeting_is_not_found():
    store, mid = seeded_store()  # owned by user 7
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)), user_id=8)
    assert ei.value.kind == "not_found"


async def test_active_meeting_is_refused_not_partially_transcribed():
    # finalize-on-read assembles a PARTIAL master mid-recording (#768); transcribing it would
    # store a partial transcript that then 409-blocks the full run forever. Refuse, typed.
    store, mid = seeded_store()
    store._meetings[mid]["status"] = "active"
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)))
    assert ei.value.kind == "not_completed"

    doc = await store.get_transcript_by_id(7, mid)
    assert doc["segments"] == []


async def test_transcript_share_viewer_cannot_transcribe():
    # Transcription is an OWNER-tier mutation (provider cost, rows written, the one run
    # consumed); the read-tier ACL admits share viewers, the transcribe gate must not.
    store, mid = seeded_store(data={"transcript_viewers": [9]})
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)), user_id=9)
    assert ei.value.kind == "not_found"


async def test_concurrent_second_run_is_refused_while_first_transcribes():
    import asyncio

    release = asyncio.Event()

    class SlowStt:
        async def transcribe(self, audio, *, language=None):
            await release.wait()
            return VERBOSE_JSON_LANGUAGE_ENGLISH

    store, mid = seeded_store()
    first = asyncio.create_task(run(store, mid, SlowStt()))
    await asyncio.sleep(0)  # let the first run enter the STT await

    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, SlowStt())
    assert ei.value.kind == "already_running"

    release.set()
    result = await first
    assert result["segments_stored"] == 2


async def test_two_replicas_asked_at_once_transcribe_the_meeting_once(monkeypatch):
    import asyncio

    from vexa_meeting_api.outputs.transcribe import service

    class OwnProcess(set):
        """Each request on a replica of its own: no process sees the other's run."""

        def add(self, meeting_id):
            pass

    monkeypatch.setattr(service, "_IN_FLIGHT", OwnProcess())
    release, calls = asyncio.Event(), []

    class SlowStt:
        async def transcribe(self, audio, *, language=None):
            calls.append(audio)
            await release.wait()
            return VERBOSE_JSON_LANGUAGE_ENGLISH

    store, mid = seeded_store()
    first = asyncio.create_task(run(store, mid, SlowStt()))
    while not calls:
        await asyncio.sleep(0)
    second = asyncio.create_task(run(store, mid, SlowStt()))
    for _ in range(20):
        await asyncio.sleep(0)
    release.set()
    results = await asyncio.gather(first, second, return_exceptions=True)

    assert len(calls) == 1
    assert isinstance(results[1], TranscribeFault) and results[1].kind == "already_running"
    assert len((await store.get_transcript_by_id(7, mid))["segments"]) == 2


async def test_a_first_run_ends_within_its_hold(monkeypatch):
    import asyncio

    from vexa_meeting_api.outputs.transcribe import service
    from vexa_meeting_api.outputs.transcripts import transcription_run

    monkeypatch.setattr(service, "TOTAL_SEC", 0.05)

    async def slow_master(meeting_id):
        await asyncio.sleep(1)
        return WAV

    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)),
                  resolver=slow_master)
    assert ei.value.kind == "unavailable"
    assert store._meetings[mid]["data"][transcription_run.FIELD]["state"] == "failed"
    assert (await store.get_transcript_by_id(7, mid))["segments"] == []


async def test_a_failed_first_run_leaves_the_missing_words_step_its_words():
    from datetime import datetime, timezone

    store, mid = seeded_store(data={"transcript_gaps": [{"start": 1.0, "end": 2.0}], "recordings": [{"id": 1}],
                                    "transcription_provider": "vexa"})
    step = await store.start_gap_fill(mid, datetime.now(timezone.utc), lease_sec=720)
    with pytest.raises(TranscribeFault):
        await run(store, mid, make_stt(lambda r: httpx.Response(500)))
    row = {"segment_id": "gap:1", "start": 1.0, "end": 2.0, "text": "found", "source": "recording"}
    assert await store.save_gap_fill(mid, step["run_id"], {"done": True}, rows=[row], gaps=[], heard_in=[1])


async def test_second_transcription_is_refused_as_conflict():
    # As in 0.10, a meeting that has a transcript is not transcribed again.
    store, mid = seeded_store(segments=[
        {"segment_id": "deferred:0:0.000", "start": 0.0, "end": 3.4,
         "text": "Hello everyone.", "language": "en"},
    ])
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)))
    assert ei.value.kind == "already_transcribed"


# --- the sealed route itself: fault kinds mapped to HTTP statuses -----------------------

def test_router_maps_faults_to_http_statuses(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from vexa_meeting_api.outputs.transcribe import build_router
    from vexa_meeting_api.outputs.transcribe.fakes import FakeSttTranscriber

    store, mid = seeded_store()
    async def stt_for(user_id):
        return FakeSttTranscriber(result=VERBOSE_JSON_LANGUAGE_ENGLISH)

    monkeypatch.setenv("VEXA_FEATURES", "recording_transcribe")
    app = FastAPI()
    app.include_router(build_router(store, stt_for, resolve_master))
    client = TestClient(app)

    assert client.post(f"/meetings/{mid}/transcribe").status_code == 401  # no identity

    monkeypatch.setenv("VEXA_FEATURES", "")
    off = client.post(f"/meetings/{mid}/transcribe", headers={"x-user-id": "7"})
    assert off.status_code == 403  # the release default
    assert off.json()["detail"]["feature"] == "recording_transcribe"
    monkeypatch.setenv("VEXA_FEATURES", "recording_transcribe")

    bad = client.post(f"/meetings/{mid}/transcribe", headers={"x-user-id": "7"}, json={"language": 5})
    assert bad.status_code == 422

    ok = client.post(f"/meetings/{mid}/transcribe", headers={"x-user-id": "7"})
    assert ok.status_code == 200
    assert ok.json() == {"meeting_id": mid, "segments_stored": 2, "language": "en"}

    conflict = client.post(f"/meetings/{mid}/transcribe", headers={"x-user-id": "7"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["reason"] == "already_transcribed"

    missing = client.post("/meetings/999999/transcribe", headers={"x-user-id": "7"})
    assert missing.status_code == 404
    assert missing.json()["detail"]["reason"] == "not_found"


# --- the backend: the caller's own bot settings decide, and only a deployment's is called -----

def test_the_backend_is_the_one_the_callers_bots_use():
    stt = transcriber_for("http://stt.test/v1", "tok", "whisper-large-v3-turbo", True)
    assert (stt.base_url, stt.token, stt.model) == ("http://stt.test/v1", "tok", "whisper-large-v3-turbo")
    assert transcriber_for("http://stt.test", None, None, True).model == "whisper-1"


def test_a_persons_own_endpoint_is_never_sent_the_recording():
    with pytest.raises(TranscribeFault) as ei:
        transcriber_for("https://stt.person.example", "their-token", None, False)
    assert ei.value.kind == "own_backend"


async def test_no_backend_is_a_typed_refusal():
    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, transcriber_for(None, None, None, True))
    assert ei.value.kind == "stt_unconfigured"


async def test_a_refused_credential_is_not_quoted_back():
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "Incorrect API key provided: sk-ab**yz"}})

    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(handler))
    assert ei.value.kind == "provider_rejected" and ei.value.status == 401
    assert "sk-ab" not in str(ei.value)


@pytest.mark.parametrize("answer", [
    {"json": {"error": {"message": "sk-live-0123456789abcdef0123 at 10.0.0.7", "code": "sk-live-0123456789"}}},
    {"json": {"detail": "test-stt-token is not known"}},
    {"json": ["not", "an", "envelope"]},
    {"text": "upstream http://stt-0.internal:8000 failed " + "x" * 100_000},
])
async def test_a_backends_own_text_goes_to_the_log_masked_and_never_to_the_caller(answer, capsys):
    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500, **answer)))
    assert ei.value.kind == "provider_rejected" and ei.value.status == 500
    assert ei.value.provider_code is None
    assert ei.value.detail == "the transcription backend answered 500"

    (line,) = [json.loads(x) for x in capsys.readouterr().out.splitlines() if "stt_refused" in x]
    logged = line["fields"]["answer"]
    assert logged and len(logged) <= 500
    assert "0123456789" not in logged and "test-stt-token" not in logged


async def test_a_webm_master_is_decoded_and_sent_as_wav():
    seen = []

    def handler(request):
        seen.append(request.read())
        return httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)

    master = b"\x1a\x45\xdf\xa3" + b"\0" * 32

    async def webm(meeting_id):
        return master

    store, mid = seeded_store()
    await run(store, mid, make_stt(handler), resolver=webm)
    assert MASTERS_DECODED[-1] == master
    assert b'filename="window.wav"' in seen[0] and b"audio/wav" in seen[0] and b"RIFF" in seen[0]


def _wav_of_seconds(seconds: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0" * (seconds * 32000))
    return buf.getvalue()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
async def test_a_long_recording_reaches_the_backend_in_windows_and_comes_back_whole():
    """The bundled service ends a request at 120 s, which a CPU passes on about two minutes of sound; so ten
    minutes go as windows. Each window is answered with a segment every 10 s of it."""
    seconds_asked = []

    def handler(request):
        body = request.read()
        with wave.open(io.BytesIO(body[body.index(b"RIFF"):]), "rb") as w:
            seconds = w.getnframes() / w.getframerate()
        seconds_asked.append(seconds)
        segments = [{"start": float(t), "end": float(t + 10), "text": f" at {t}"} for t in range(0, int(seconds), 10)]
        return httpx.Response(200, json={"language": "en", "segments": segments})

    stt = HttpSttTranscriber(base_url="http://stt.test", token="t", model="m", transport=httpx.MockTransport(handler))
    result = await stt.transcribe(_wav_of_seconds(600))

    assert len(seconds_asked) > 1 and max(seconds_asked) <= 30
    starts = [s["start"] for s in result["segments"]]
    assert starts == [float(t) for t in range(0, 600, 10)]
    assert all(s["end"] == s["start"] + 10 for s in result["segments"])
    assert result["language"] == "en"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
async def test_a_recording_ffmpeg_cannot_read_is_no_recording():
    stt = HttpSttTranscriber(base_url="http://stt.test", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(TranscribeFault) as refused:
        await stt.transcribe(b"RIFF" + b"\x01" * 64)
    assert refused.value.kind == "no_recording"


async def test_captured_chat_is_not_a_transcript():
    store, mid = seeded_store(segments=[
        {"segment_id": "chat:1", "start": 1.0, "end": 1.0, "text": "link?", "source": "chat"},
    ])
    result = await run(store, mid, make_stt(lambda r: httpx.Response(200, json=VERBOSE_JSON_LANGUAGE_ENGLISH)))
    assert result["segments_stored"] == 2


async def test_a_meeting_deleted_while_it_is_transcribed_gets_nothing_written():
    store, mid = seeded_store()

    class DeletedMeanwhile:
        async def transcribe(self, audio, *, language=None):
            store._meetings[mid]["data"]["artifact_deletion"] = {"at": "now"}
            return VERBOSE_JSON_LANGUAGE_ENGLISH

    written = []
    store.upsert_segments = lambda *a: written.append(a)
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, DeletedMeanwhile())
    assert ei.value.kind == "not_found" and not written


async def test_a_process_takes_a_bounded_number_of_recordings(monkeypatch):
    from vexa_meeting_api.outputs.transcribe import service

    monkeypatch.setattr(service, "_IN_FLIGHT", {-1, -2})
    store, mid = seeded_store()
    with pytest.raises(TranscribeFault) as ei:
        await run(store, mid, make_stt(lambda r: httpx.Response(500)))
    assert ei.value.kind == "busy"


async def test_a_recording_being_deleted_gives_no_audio():
    from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
    from vexa_meeting_api.outputs.transcribe import master_audio_resolver

    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=1, user_id=7, session_uid="s")
    key = "recordings/7/9/s/audio/master.wav"
    await storage.upload(key, b"RIFF-audio", content_type="audio/wav")
    recording = {"id": 9, "media_files": [{"type": "audio", "format": "wav", "storage_path": key}]}
    repo._meetings[1]["recordings"] = [recording]
    resolve = master_audio_resolver(repo, storage)
    assert await resolve(1) is not None, "a kept recording is read"

    repo._meetings[1]["recordings"] = [{**recording, "deletion_pending": True}]
    assert await resolve(1) is None


@pytest.mark.parametrize("resolver_of", ["master_audio_resolver", "every_master_resolver"])
async def test_a_recording_that_cannot_be_assembled_is_no_recording_not_unavailable(resolver_of):
    import vexa_meeting_api.outputs.transcribe as transcribe
    from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage

    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=1, user_id=7, session_uid="s")
    prefix = "recordings/7/9/s/audio/"
    for seq, chunk in enumerate((b"RIFF" + b"\x00" * 40, b"not a wav chunk at all, the format changed")):
        await storage.upload(f"{prefix}{seq:06d}.wav", chunk, content_type="audio/wav")
    repo._meetings[1]["recordings"] = [{"id": 9, "media_files": [
        {"type": "audio", "format": "wav", "storage_path": f"{prefix}000000.wav", "chunk_count": 2}]}]
    resolve = getattr(transcribe, resolver_of)(repo, storage)
    with pytest.raises(TranscribeFault) as ei:
        if resolver_of == "master_audio_resolver":
            await resolve(1)
        else:
            async for _ in resolve(1):
                pass
    assert ei.value.kind == "no_recording"


async def test_a_broken_recording_is_passed_over_for_one_that_assembles():
    """A meeting whose bot was sent again: its first recording cannot be put together, its second can."""
    from vexa_meeting_api.outputs.recordings.fakes import InMemoryRecordingRepo, InMemoryStorage
    from vexa_meeting_api.outputs.transcribe import master_audio_resolver

    repo, storage = InMemoryRecordingRepo(), InMemoryStorage()
    repo.seed(meeting_id=1, user_id=7, session_uid="s")
    prefix = "recordings/7/9/s/audio/"
    for seq, chunk in enumerate((b"RIFF" + b"\x00" * 40, b"not a wav chunk at all, the format changed")):
        await storage.upload(f"{prefix}{seq:06d}.wav", chunk, content_type="audio/wav")
    good = "recordings/7/10/s2/audio/master.wav"
    await storage.upload(good, b"RIFF-audio", content_type="audio/wav")
    repo._meetings[1]["recordings"] = [
        {"id": 9, "media_files": [{"type": "audio", "format": "wav", "storage_path": f"{prefix}000000.wav",
                                   "chunk_count": 2}]},
        {"id": 10, "media_files": [{"type": "audio", "format": "wav", "storage_path": good}]},
    ]
    assert await master_audio_resolver(repo, storage)(1) == b"RIFF-audio"


def _seconds_of_silence(seconds):
    async def decode(master, target):
        target.write_bytes(b"\0" * (seconds * 32000))
    return decode


def _language_sent(request):
    body = request.read()
    at = body.find(b'name="language"')
    return None if at < 0 else body[at:].split(b"\r\n\r\n", 1)[1].split(b"\r\n", 1)[0].decode()


async def test_later_windows_are_asked_in_the_language_the_first_was_heard_in():
    sent = []

    def handler(request):
        sent.append(_language_sent(request))
        return httpx.Response(200, json={"language": "Russian" if len(sent) == 1 else "English",
                                         "segments": [{"start": 1.0, "end": 2.0, "text": " da"}]})

    stt = HttpSttTranscriber(base_url="http://stt.test", transport=httpx.MockTransport(handler),
                             decode=_seconds_of_silence(70))
    result = await stt.transcribe(b"master")
    assert sent == [None, "ru", "ru"]
    assert result["language"] == "Russian"

    sent.clear()
    stt = HttpSttTranscriber(base_url="http://stt.test", transport=httpx.MockTransport(handler),
                             decode=_seconds_of_silence(70))
    await stt.transcribe(b"master", language="de")
    assert sent == ["de", "de", "de"]


async def test_a_window_without_a_segment_to_leave_out_is_followed_at_its_end():
    """One segment that runs past the window's edge is kept, and the next window starts 30 s on."""
    def handler(request):
        return httpx.Response(200, json={"language": "en", "segments": [{"start": 5.0, "end": 30.0, "text": " on"}]})

    stt = HttpSttTranscriber(base_url="http://stt.test", transport=httpx.MockTransport(handler),
                             decode=_seconds_of_silence(70))
    result = await stt.transcribe(b"master")
    assert [(s["start"], s["end"]) for s in result["segments"]] == [(5.0, 30.0), (35.0, 60.0), (65.0, 90.0)]


async def test_ffmpeg_is_stopped_when_the_runs_time_is_over(monkeypatch, tmp_path):
    from vexa_meeting_api.outputs.transcribe import adapters
    from vexa_meeting_api.outputs.transcribe.service import TOTAL_SEC

    given = []

    def run(tool, args, timeout):
        given.append(timeout)
        Path(args[-1]).write_bytes(b"\0" * 32000)
        return b""

    monkeypatch.setattr(adapters.upload_audio, "_run", run)
    await adapters.decode_master(b"master", tmp_path / "master.pcm")
    assert given == [TOTAL_SEC]
