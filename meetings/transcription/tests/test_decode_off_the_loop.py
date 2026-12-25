"""Decoding runs in the transcription executor, never on the event loop, and so does reading the file.

faster-whisper's ``model.transcribe`` returns a lazy segments generator and decodes while it is
iterated. The stand-in model blocks inside that generator, so a decode on the event loop shows as
an unanswered /health and as a request that outlives TRANSCRIPTION_TIMEOUT_S.
"""
from __future__ import annotations

import asyncio
import io
import threading
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
import soundfile as sf

from conftest import make_service

WAIT_S = 3.0


def _segment(start, end, text, words=None):
    return SimpleNamespace(start=start, end=end, text=text, avg_logprob=-0.2,
                           compression_ratio=1.1, no_speech_prob=0.01, words=words)


class _LazyModel:
    """``transcribe`` returns at once; the generator does the work, held until ``release``."""

    def __init__(self, segments, *, hold=False):
        self._segments = segments
        self._hold = hold
        self.started = threading.Event()
        self.release = threading.Event()
        self.decode_threads: set[int] = set()

    def transcribe(self, _audio, **_kwargs):
        def decode():
            self.decode_threads.add(threading.get_ident())
            self.started.set()
            if self._hold:
                self.release.wait(WAIT_S)
            yield from self._segments

        return decode(), SimpleNamespace(language="en", language_probability=0.97)


def _client(service):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=service.app), base_url="http://test",
                             headers={"X-API-Key": service.settings.api_token})


def _post(client, **data):
    buf = io.BytesIO()
    sf.write(buf, np.zeros(8000, dtype=np.float32), 16000, format="WAV")
    return client.post("/v1/audio/transcriptions",
                       files={"file": ("a.wav", buf.getvalue(), "audio/wav")},
                       data={"model": "m", "response_format": "verbose_json", **data})


async def test_health_answers_while_a_request_is_decoding():
    model = _LazyModel([_segment(0.0, 0.4, " hello"), _segment(0.4, 0.9, " there")], hold=True)
    service = make_service(model)
    async with _client(service) as client:
        request = asyncio.create_task(_post(client))
        assert await asyncio.to_thread(model.started.wait, WAIT_S)
        assert (await client.get("/health")).status_code == 200
        assert not request.done(), "the decode finished before /health was served"
        model.release.set()
        response = await request

    assert model.decode_threads and threading.get_ident() not in model.decode_threads
    body = response.json()
    assert body["text"] == "hello there"
    assert [s["id"] for s in body["segments"]] == [0, 1]
    assert body["duration"] == pytest.approx(0.9)


async def test_a_decode_that_never_ends_times_out_and_frees_the_slot():
    model = _LazyModel([_segment(0.0, 0.4, "late")], hold=True)
    service = make_service(model, time_limit_s=0.1)
    async with _client(service) as client:
        response = await _post(client)
    model.release.set()
    assert response.status_code == 504
    assert service.slots._free._value == service.settings.load.max_active


async def test_word_timestamps_survive_the_executor():
    word = SimpleNamespace(word="hello", start=0.0, end=0.3, probability=0.9)
    service = make_service(_LazyModel([_segment(0.0, 0.3, "hello", words=[word])]))
    async with _client(service) as client:
        response = await _post(client, timestamp_granularities="word")
    assert response.json()["segments"][0]["words"] == [
        {"word": "hello", "start": 0.0, "end": 0.3, "probability": 0.9}]


async def test_health_answers_while_a_file_is_being_read(monkeypatch):
    from vexa_transcription import app as routes

    reading, release = threading.Event(), threading.Event()
    read = routes.decode

    def held_read(body):
        reading.set()
        try:
            release.wait(WAIT_S)
            return read(body)
        finally:
            reading.clear()

    monkeypatch.setattr(routes, "decode", held_read)
    service = make_service(_LazyModel([_segment(0.0, 0.4, " hello")]))
    async with _client(service) as client:
        request = asyncio.create_task(_post(client))
        assert await asyncio.to_thread(reading.wait, WAIT_S)
        assert (await client.get("/health")).status_code == 200
        assert reading.is_set(), "/health was served only after the file was read"
        release.set()
        response = await request
    assert response.json()["text"] == "hello"
