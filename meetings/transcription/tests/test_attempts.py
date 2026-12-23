"""Which attempt becomes the answer, and what an unreadable file gives."""
from __future__ import annotations

import io
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from conftest import make_service
from vexa_transcription import audio
from vexa_transcription.settings import DecodingSettings


def _said(text, *, logprob=-0.2, ratio=1.1, no_speech=0.01):
    return SimpleNamespace(start=0.0, end=0.5, text=text, avg_logprob=logprob, compression_ratio=ratio,
                           no_speech_prob=no_speech, words=None)


class _Script:
    """Answers its attempts in turn and remembers the temperatures."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.temperatures = []

    def transcribe(self, _audio, **options):
        self.temperatures.append(options["temperature"])
        return iter(self.answers.pop(0)), SimpleNamespace(language="en", language_probability=0.9)


def _post(service, body=None, **fields):
    if body is None:
        wav = io.BytesIO()
        sf.write(wav, np.zeros((1600, 2), dtype=np.float32), 16000, format="WAV")
        body = wav.getvalue()
    return service.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", body, "audio/wav")},
                               data={"model": "m", **fields})


FALLBACK = DecodingSettings(temperature_fallback=True)


def test_only_the_callers_temperature_is_tried_by_default():
    model = _Script([_said("looped", ratio=9.0)])
    body = _post(make_service(model), temperature="0.4").json()
    assert model.temperatures == [0.4]
    assert body["text"] == "looped", "a doubtful answer is still given when there is no other"


def test_the_first_believed_attempt_is_the_answer():
    model = _Script([_said("looped", ratio=9.0)], [_said("unsure", logprob=-2.0)], [_said(" real ")])
    body = _post(make_service(model, decoding=FALLBACK)).json()
    assert model.temperatures == [0.0, 0.2, 0.4]
    assert (body["text"], body["duration"]) == ("real", 0.5)


def test_when_none_is_believed_the_last_attempt_is_the_answer():
    model = _Script(*[[_said(f"loop {n}", ratio=9.0)] for n in range(6)])
    assert _post(make_service(model, decoding=FALLBACK)).json()["text"] == "loop 5"


def test_silence_is_an_empty_answer_of_no_length():
    model = _Script([_said("thanks for watching", logprob=-3.0, no_speech=0.9)])
    body = _post(make_service(model, decoding=FALLBACK)).json()
    assert body == {"text": "", "language": "en", "language_probability": 0.9, "duration": 0.0, "segments": []}


def test_a_failure_of_the_model_is_500_with_its_reason_and_frees_the_slot():
    class Broken:
        def transcribe(self, *_a, **_k):
            raise RuntimeError("out of memory")

    service = make_service(Broken())
    r = _post(service)
    assert (r.status_code, r.json()) == (500, {"detail": "out of memory"})
    assert service.slots.active == {"realtime": 0, "deferred": 0}


def test_a_file_nothing_can_read_is_400_and_leaves_no_temporary_file(monkeypatch, tmp_path):
    monkeypatch.setattr(audio.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(audio.subprocess, "run",
                        lambda *_a, **_k: SimpleNamespace(returncode=1, stderr=b"no such format"))
    r = _post(make_service(_Script()), b"not audio")
    assert (r.status_code, r.json()["detail"]) == (400, "Failed to decode audio file: ffmpeg failed: no such format")
    assert list(tmp_path.iterdir()) == []


def test_without_ffmpeg_the_answer_says_to_install_it(monkeypatch):
    def missing(*_a, **_k):
        raise FileNotFoundError("ffmpeg")

    monkeypatch.setattr(audio.subprocess, "run", missing)
    r = _post(make_service(_Script()), b"not audio")
    assert r.status_code == 400
    assert r.json()["detail"].endswith("Install ffmpeg for webm/opus support.")


@pytest.mark.parametrize("env,paths", [("production", 404), ("development", 200)])
def test_the_api_pages_are_off_in_production(env, paths):
    from dataclasses import replace

    from fastapi.testclient import TestClient

    from vexa_transcription import create_app
    from vexa_transcription.settings import read_settings

    service = make_service()
    settings = replace(service.settings, public_docs=read_settings({"VEXA_ENV": env}).public_docs)
    client = TestClient(create_app(settings, service.transcriber))
    assert {client.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")} == {paths}
