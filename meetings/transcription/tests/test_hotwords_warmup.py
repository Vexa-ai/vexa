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

from conftest import make_service
from vexa_transcription import model as model_file
from vexa_transcription.model import WhisperTranscriber, warm_up
from vexa_transcription.settings import ModelSettings, read_settings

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


def test_hotwords_and_prompt_reach_the_model():
    fake = FakeModel()
    client = make_service(fake).client
    r = _post(client, {"prompt": "Robin, Robin from the project team.", "hotwords": " Robin "})
    assert r.status_code == 200
    assert fake.calls[0]["initial_prompt"] == "Robin, Robin from the project team."
    assert fake.calls[0]["hotwords"] == "Robin"


def test_no_hotwords_sends_none():
    fake = FakeModel()
    client = make_service(fake).client
    assert _post(client, {"hotwords": "   "}).status_code == 200
    assert _post(client, {}).status_code == 200
    assert [c["hotwords"] for c in fake.calls] == [None, None]


def test_warm_up_runs_one_unfiltered_inference():
    fake = FakeModel()
    warm_up(fake)
    assert len(fake.calls) == 1
    assert fake.calls[0]["vad_filter"] is False
    assert fake.calls[0]["beam_size"] == 1


def test_a_failed_warm_up_does_not_stop_the_worker():
    warm_up(FakeModel(fail=True))


async def _start(monkeypatch, **values) -> tuple[WhisperTranscriber, FakeModel]:
    """Run the start with a stand-in for the model class; return the service's side and the model it loaded."""
    loaded = FakeModel()
    monkeypatch.setattr(model_file, "WhisperModel", lambda **_: loaded)
    transcriber = WhisperTranscriber(ModelSettings(size="tiny", device="cpu", **values), slots=1)
    await transcriber.load()
    assert transcriber.loaded
    return transcriber, loaded


def test_the_worker_starts_without_a_warm_up_unless_asked(monkeypatch):
    assert read_settings({}).model.warm_up is False
    assert read_settings({"WARMUP": "true"}).model.warm_up is True
    assert asyncio.run(_start(monkeypatch))[1].calls == []


def test_the_model_is_published_only_after_the_warm_up(monkeypatch):
    seen = []
    loading = []
    monkeypatch.setattr(model_file, "WhisperModel", lambda **_: FakeModel())
    monkeypatch.setattr(model_file, "warm_up", lambda m: seen.append(loading[0].loaded))
    loading.append(WhisperTranscriber(ModelSettings(size="tiny", device="cpu", warm_up=True), slots=1))
    asyncio.run(loading[0].load())
    assert seen == [False], "/health must not turn healthy while the warm-up runs"
    assert loading[0].loaded


def test_the_model_is_loaded_as_the_settings_say(monkeypatch):
    asked = []
    monkeypatch.setattr(model_file, "WhisperModel", lambda **options: asked.append(options))
    for settings in (ModelSettings(size="tiny", device="cpu", cpu_threads=6), ModelSettings(cpu_threads=6)):
        asyncio.run(WhisperTranscriber(settings, slots=1).load())
    common = {"compute_type": "int8", "download_root": "/app/models"}
    assert asked == [{"model_size_or_path": "tiny", "device": "cpu", "cpu_threads": 6, **common},
                     {"model_size_or_path": "large-v3-turbo", "device": "cuda", **common}]
