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


def test_transcribe_requires_token_when_configured(client, monkeypatch):
    import vexa_transcription.app as svc

    monkeypatch.setattr(svc, "API_TOKEN", "secret-token")
    # No X-API-Key / Bearer → rejected before any model work.
    r = client.post(
        "/v1/audio/transcriptions",
        files={"file": ("a.wav", b"RIFF....", "audio/wav")},
        data={"model": "large-v3-turbo"},
    )
    assert r.status_code == 401


def test_transcribe_rejects_missing_file(client, monkeypatch):
    import vexa_transcription.app as svc

    # No token configured → auth open; FastAPI multipart validation rejects the missing file.
    monkeypatch.setattr(svc, "API_TOKEN", "")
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
def test_word_timestamps_are_read_from_either_spelling(client, monkeypatch, fields, words):
    import vexa_transcription.app as svc

    fake = _FakeModel()
    monkeypatch.setattr(svc, "API_TOKEN", "")
    monkeypatch.setattr(svc, "model", fake)
    wav = io.BytesIO()
    sf.write(wav, np.zeros(16000, dtype=np.float32), 16000, format="WAV")
    r = client.post("/v1/audio/transcriptions", files={"file": ("a.wav", wav.getvalue(), "audio/wav")},
                    data={"model": "whisper-1", "response_format": "verbose_json", **fields})
    assert r.status_code == 200, r.text
    assert set(fake.word_timestamps) == {words}
    assert ("words" in r.json()["segments"][0]) is words
