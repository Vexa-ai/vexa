"""OpenAI-compatible transcription endpoint — auth + request-validation contract.

The happy path (real model inference) is a GPU/integration concern, exercised by the deploy
unit's smoke, not the unit gate. Here we pin the seam the bot's whisper client relies on:
token auth and multipart validation, both reachable without loading a model.
"""
from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from conftest import make_service


def test_transcribe_requires_the_token():
    client = make_service().stranger
    # No X-API-Key / Bearer → rejected before any model work.
    r = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("a.wav", b"RIFF....", "audio/wav")},
        data={"model": "large-v3-turbo"},
    )
    assert r.status_code == 401


@pytest.mark.parametrize("headers,status", [
    ({"X-API-Key": "secret-token"}, 200),
    ({"Authorization": "Bearer secret-token"}, 200),
    ({"X-API-Key": "wrong", "Authorization": "Bearer secret-token"}, 200),
    ({"X-API-Key": "wrong"}, 401),
    ({"X-API-Key": ""}, 401),
    ({"Authorization": "Bearer "}, 401),
    ({"Authorization": "Bearer secret"}, 401),
    ({"Authorization": "Basic secret-token"}, 401),
    ({"Authorization": "secret-token"}, 401),
])
def test_either_header_carries_the_token_and_nothing_else_passes(headers, status):
    client = make_service(_FakeModel(), token="secret-token").stranger
    wav = io.BytesIO()
    sf.write(wav, np.zeros(1600, dtype=np.float32), 16000, format="WAV")
    r = client.post("/v1/audio/transcriptions", headers=headers, data={"model": "m"},
                    files={"file": ("a.wav", wav.getvalue(), "audio/wav")})
    assert r.status_code == status


def test_transcribe_rejects_missing_file(client):
    # The token is there; FastAPI multipart validation rejects the missing file.
    r = client.post("/v1/audio/transcriptions", data={"model": "large-v3-turbo"})
    assert r.status_code == 422


class _FakeModel:
    """Answers one segment with one word, and remembers whether words were asked for."""

    def __init__(self):
        self.word_timestamps = []

    def transcribe(self, audio, **kw):
        self.word_timestamps.append(kw["word_timestamps"])
        word = SimpleNamespace(word=" hello", start=0.0, end=0.4, probability=0.9)
        segment = SimpleNamespace(start=0.0, end=0.4, text=" hello", avg_logprob=-0.1,
                                  compression_ratio=1.0, no_speech_prob=0.0, words=[word])
        return [segment], SimpleNamespace(language="en", language_probability=1.0)


@pytest.mark.parametrize("fields,words", [
    ({"timestamp_granularities": "word"}, True),
    ({"timestamp_granularities[]": ["segment", "word"]}, True),
    ({"timestamp_granularities[]": "segment"}, False),
    ({}, False),
])
def test_word_timestamps_are_read_from_either_spelling(fields, words):
    fake = _FakeModel()
    wav = io.BytesIO()
    sf.write(wav, np.zeros(16000, dtype=np.float32), 16000, format="WAV")
    r = make_service(fake).client.post("/v1/audio/transcriptions", files={"file": ("a.wav", wav.getvalue(), "audio/wav")},
                    data={"model": "whisper-1", "response_format": "verbose_json", **fields})
    assert r.status_code == 200, r.text
    assert set(fake.word_timestamps) == {words}
    assert ("words" in r.json()["segments"][0]) is words


@pytest.mark.parametrize("fields,named", [
    ({"temperature": "abc"}, "temperature must be a number"),
    ({"temperature": "nan"}, "temperature must be a number"),
    ({"max_speech_duration_s": "long"}, "max_speech_duration_s must be a number"),
    ({"max_speech_duration_s": "-inf"}, "max_speech_duration_s must be a number"),
    ({"min_silence_duration_ms": "160.5"}, "min_silence_duration_ms must be a whole number"),
    ({"task": "foo"}, "task must be transcribe or translate"),
])
def test_a_field_it_cannot_use_is_refused_and_takes_no_slot(fields, named):
    """The bot sends a request again after a 500, so a field the service cannot use must not be one."""
    fake = _FakeModel()
    service = make_service(fake)
    wav = io.BytesIO()
    sf.write(wav, np.zeros(1600, dtype=np.float32), 16000, format="WAV")
    r = service.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", wav.getvalue(), "audio/wav")},
                            data={"model": "m", **fields})
    assert r.status_code == 400
    assert r.json()["detail"] == named
    assert fake.word_timestamps == []
    assert service.slots._free._value == service.settings.load.max_active


@pytest.mark.parametrize("fields", [{"temperature": ""}, {"temperature": "0.2"}, {"min_silence_duration_ms": " 300 "},
                                    {"max_speech_duration_s": "12.5"}, {"max_speech_duration_s": "inf"},
                                    {"max_speech_duration_s": "Infinity"}, {"task": "translate"}])
def test_a_field_it_can_use_is_taken(fields):
    wav = io.BytesIO()
    sf.write(wav, np.zeros(1600, dtype=np.float32), 16000, format="WAV")
    r = make_service(_FakeModel()).client.post(
        "/v1/audio/transcriptions", files={"file": ("a.wav", wav.getvalue(), "audio/wav")}, data={"model": "m", **fields})
    assert r.status_code == 200, r.text
