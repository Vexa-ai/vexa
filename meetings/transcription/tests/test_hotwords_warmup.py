"""hotwords reach faster-whisper, and the startup warm-up runs one inference without failing the worker.

A fake model stands in for faster-whisper: the test pins what the handler hands to
model.transcribe, not recognition quality (that is measured live).
"""
from __future__ import annotations

import asyncio
import io
from types import SimpleNamespace

import numpy as np
import soundfile as sf

import vexa_transcription.app as svc

SAMPLE_RATE = 16000


class FakeModel:
    def __init__(self, fail: bool = False):
        self.calls: list[dict] = []
        self.fail = fail

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("boom")
        return iter([]), SimpleNamespace(language="en", language_probability=1.0)


def _wav() -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.zeros(SAMPLE_RATE // 2, dtype=np.float32), SAMPLE_RATE, format="WAV")
    return buf.getvalue()


def _post(client, data):
    return client.post(
        "/v1/audio/transcriptions",
        files={"file": ("a.wav", _wav(), "audio/wav")},
        data={"model": "whisper-1", "response_format": "json", **data},
    )


def test_hotwords_and_prompt_reach_the_model(client, monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(svc, "model", fake)
    monkeypatch.setattr(svc, "API_TOKEN", "")
    r = _post(client, {"prompt": "Robin, Robin from the project team.", "hotwords": " Robin "})
    assert r.status_code == 200
    assert fake.calls[0]["initial_prompt"] == "Robin, Robin from the project team."
    assert fake.calls[0]["hotwords"] == "Robin"


def test_no_hotwords_sends_none(client, monkeypatch):
    fake = FakeModel()
    monkeypatch.setattr(svc, "model", fake)
    monkeypatch.setattr(svc, "API_TOKEN", "")
    assert _post(client, {"hotwords": "   "}).status_code == 200
    assert _post(client, {}).status_code == 200
    assert [c["hotwords"] for c in fake.calls] == [None, None]


def test_warm_up_runs_one_unfiltered_inference():
    fake = FakeModel()
    svc._warm_up(fake)
    assert len(fake.calls) == 1
    assert fake.calls[0]["vad_filter"] is False
    assert fake.calls[0]["beam_size"] == 1


def test_a_failed_warm_up_does_not_stop_the_worker():
    svc._warm_up(FakeModel(fail=True))


async def _start(monkeypatch, **values) -> FakeModel:
    """Run the startup with a stand-in for the model class; return the model it loaded."""
    loaded = FakeModel()
    monkeypatch.setattr(svc, "WhisperModel", lambda **_: loaded)
    monkeypatch.setattr(svc, "model", None)
    monkeypatch.setattr(svc, "DEVICE", "cpu")
    monkeypatch.setattr(svc, "MODEL_SIZE", "tiny")
    for name, value in values.items():
        monkeypatch.setattr(svc, name, value)
    await svc.startup_event()
    assert svc.model is loaded
    return loaded


def test_the_worker_starts_without_a_warm_up_unless_asked(monkeypatch):
    assert svc.WARMUP is False
    assert asyncio.run(_start(monkeypatch)).calls == []


def test_the_model_is_published_only_after_the_warm_up(monkeypatch):
    seen = []
    monkeypatch.setattr(svc, "_warm_up", lambda m: seen.append(svc.model))
    asyncio.run(_start(monkeypatch, WARMUP=True))
    assert seen == [None], "/health must not turn healthy while the warm-up runs"
