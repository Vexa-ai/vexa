"""The service against the transcription.v1 goldens: it accepts the `Request` examples and gives the
`Answer` and `Error` examples. A stand-in model returns the golden's own segments, so what is under
test is the shape of the answer, not the transcription.
"""
from __future__ import annotations

import asyncio
import io
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

import vexa_transcription.app as svc

GOLDEN = Path(__file__).resolve().parents[2] / "shared" / "contracts" / "transcription.v1" / "golden"
REQUESTS = ("Request.minimal", "Request.full", "Request.fallback")


def _golden(name: str) -> dict:
    return json.loads((GOLDEN / f"{name}.json").read_text(encoding="utf-8"))


class _Model:
    """Stands in for WhisperModel: returns an `Answer` golden's segments and records the call."""

    def __init__(self, answer: dict) -> None:
        self._answer = answer
        self.options: dict = {}

    def transcribe(self, _audio, **options):
        self.options = options
        segments = [
            SimpleNamespace(**{**s, "words": [SimpleNamespace(**w, probability=0.9) for w in s["words"]]})
            for s in self._answer["segments"]
        ]
        info = SimpleNamespace(
            language=self._answer["language"], language_probability=self._answer["language_probability"]
        )
        return iter(segments), info


def _post(client, request: dict):
    file = request["file"]
    audio = io.BytesIO()
    sf.write(audio, np.zeros(1600, dtype=np.float32), 16000, format=file["filename"].split(".")[1].upper())
    return client.post(
        "/v1/audio/transcriptions",
        headers={"Authorization": request["authorization"]} if "authorization" in request else {},
        files={"file": (file["filename"], audio.getvalue(), file["content_type"])},
        data=request["fields"],
    )


def _named_in(golden, answer):
    """`answer` cut down to the fields `golden` names: the contract lets the service send more."""
    if isinstance(golden, dict):
        return {k: _named_in(v, answer[k]) for k, v in golden.items() if k in answer}
    if isinstance(golden, list) and len(golden) == len(answer):
        return [_named_in(g, a) for g, a in zip(golden, answer)]
    return answer


@pytest.fixture(autouse=True)
def _open(monkeypatch):
    monkeypatch.setattr(svc, "API_TOKEN", "")


@pytest.mark.parametrize("request_name", REQUESTS)
@pytest.mark.parametrize("answer_name", ["Answer.segments", "Answer.empty"])
def test_a_golden_request_gets_the_golden_answer(client, monkeypatch, request_name, answer_name):
    golden = _golden(answer_name)
    monkeypatch.setattr(svc, "model", _Model(golden))
    r = _post(client, _golden(request_name))
    assert r.status_code == 200
    assert _named_in(golden, r.json()) == golden


def test_every_field_of_the_full_request_reaches_the_model(client, monkeypatch):
    request = _golden("Request.full")
    model = _Model(_golden("Answer.empty"))
    monkeypatch.setattr(svc, "model", model)
    monkeypatch.setattr(svc, "API_TOKEN", request["authorization"].removeprefix("Bearer "))
    assert _post(client, request).status_code == 200
    fields = request["fields"]
    assert model.options["language"] == fields["language"]
    assert model.options["initial_prompt"] == fields["prompt"]
    assert model.options["word_timestamps"] is True
    vad = model.options["vad_parameters"]
    assert vad["max_speech_duration_s"] == float(fields["max_speech_duration_s"])
    assert vad["min_silence_duration_ms"] == int(fields["min_silence_duration_ms"])


def test_a_full_service_gives_the_golden_busy_error(client, loaded, monkeypatch):
    monkeypatch.setattr(svc, "transcription_semaphore", asyncio.Semaphore(0))
    r = _post(client, _golden("Request.minimal"))
    got = {"status": r.status_code, "retry_after": r.headers["Retry-After"], "body": r.json()}
    assert got == _golden("Error.busy")


def test_a_missing_token_gives_the_golden_unauthorized_error(client, monkeypatch):
    monkeypatch.setattr(svc, "API_TOKEN", "example-token")
    r = _post(client, _golden("Request.minimal"))
    assert {"status": r.status_code, "body": r.json()} == _golden("Error.unauthorized")
