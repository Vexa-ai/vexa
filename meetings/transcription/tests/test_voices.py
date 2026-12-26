"""/v1/audio/voices: when each voice speaks, and nothing of what describes a voice leaves the call."""
from __future__ import annotations

import io
import logging
import os
import tempfile

import numpy as np
import soundfile as sf
from fastapi.testclient import TestClient

from conftest import TOKEN
from vexa_transcription.app import create_app
from vexa_transcription.model import WhisperTranscriber
from vexa_transcription.settings import DecodingSettings, LoadSettings, ModelSettings, Settings
from vexa_transcription.voices import Piece, pieces, read_voices_settings, separator_from

#: A value the stand-in model computes; it must never be seen outside the call.
MARK = 0.7312345


class Stand:
    """A separator over 3 slots: slot 2 speaks first, then slot 0; slot 1 only for 0.1 s (noise)."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.held = []

    def activity(self, samples: np.ndarray) -> np.ndarray:
        if self.fail:
            raise RuntimeError(f"inside the model {MARK}")
        frames = np.zeros((len(samples) // 160, 3), dtype=np.float32)
        frames[0:100, 2] = MARK
        frames[150:300, 0] = MARK
        frames[200:210, 1] = MARK
        self.held.append(frames)
        return frames


def wav(seconds: float = 3.0) -> bytes:
    out = io.BytesIO()
    sf.write(out, np.zeros(int(16000 * seconds), dtype=np.float32), 16000, format="WAV")
    return out.getvalue()


def service(separator=None) -> TestClient:
    settings = Settings(api_token=TOKEN, model=ModelSettings(device="cpu"), decoding=DecodingSettings(),
                        load=LoadSettings(max_active=2))
    app = create_app(settings, WhisperTranscriber(settings.model, slots=2), separator=separator)
    return TestClient(app, headers={"X-API-Key": TOKEN})


def test_pieces_are_numbered_by_first_speech_and_noise_is_dropped():
    assert pieces(Stand(), np.zeros(48000, dtype=np.float32)) == [Piece(0.0, 1.0, 1), Piece(1.5, 3.0, 2)]


def test_off_without_a_model_folder():
    assert separator_from(read_voices_settings({})) is None
    r = service().post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert (r.status_code, r.json()["detail"]) == (404, "voices_off")


def test_the_token_is_required():
    r = TestClient(service(Stand).app).post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert r.status_code in (401, 403)


def test_the_answer_holds_times_and_numbers_only_and_nothing_reaches_disk_or_log(caplog, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    temp_before = set(os.listdir(tempfile.gettempdir()))
    stand = Stand()
    caplog.set_level(logging.DEBUG)
    r = service(lambda: stand).post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert r.status_code == 200
    body = r.json()
    assert body == {"duration": 3.0, "voices": 2, "pieces": [
        {"start": 0.0, "end": 1.0, "voice": 1}, {"start": 1.5, "end": 3.0, "voice": 2}]}
    assert str(MARK)[:6] not in r.text
    assert all(str(MARK)[:6] not in rec.getMessage() for rec in caplog.records)
    assert list(tmp_path.iterdir()) == []
    assert set(os.listdir(tempfile.gettempdir())) <= temp_before
    assert len(stand.held) == 1  # computed once, in the call; the service keeps no reference to it


def test_a_failure_says_so_and_logs_only_its_kind(caplog):
    caplog.set_level(logging.DEBUG)
    r = service(lambda: Stand(fail=True)).post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert (r.status_code, r.json()["detail"]) == (500, "voices_failed")
    assert all(str(MARK)[:6] not in rec.getMessage() for rec in caplog.records)


def test_the_separator_loads_once():
    loads = []

    def load():
        loads.append(1)
        return Stand()

    c = service(load)
    for _ in range(2):
        assert c.post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")}).status_code == 200
    assert loads == [1]


class Coarse(Stand):
    """A model whose frames are 80 ms, not the 10 ms the times are read in."""

    def activity(self, samples):
        frames = super().activity(samples)
        return frames[::8].copy()


def test_frames_that_do_not_cover_the_sound_fail_rather_than_shrink_every_time():
    r = service(lambda: Coarse()).post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert (r.status_code, r.json()["detail"]) == (500, "voices_failed")


def test_a_sound_longer_than_the_longest_is_refused_before_the_model_runs():
    stand = Stand()
    settings = Settings(api_token=TOKEN, model=ModelSettings(device="cpu"), decoding=DecodingSettings(),
                        load=LoadSettings(max_active=2))
    app = create_app(settings, WhisperTranscriber(settings.model, slots=2), separator=lambda: stand,
                     voices_longest_s=2.0)
    r = TestClient(app, headers={"X-API-Key": TOKEN}).post(
        "/v1/audio/voices", files={"file": ("a.wav", wav(3.0), "audio/wav")})
    assert (r.status_code, r.json()["detail"]) == (413, "too_long")
    assert stand.held == []


def test_the_longest_sound_is_a_voice_note_unless_the_operator_says_otherwise():
    assert read_voices_settings({}).longest_s == 1800.0
    assert read_voices_settings({"VOICES_LONGEST_S": "600"}).longest_s == 600.0


def test_a_voice_note_takes_no_slot_kept_for_live_meetings():
    settings = Settings(api_token=TOKEN, model=ModelSettings(device="cpu"), decoding=DecodingSettings(),
                        load=LoadSettings(max_active=1, realtime_reserved=1))
    app = create_app(settings, WhisperTranscriber(settings.model, slots=1), separator=Stand)
    r = TestClient(app, headers={"X-API-Key": TOKEN}).post("/v1/audio/voices", files={"file": ("a.wav", wav(), "audio/wav")})
    assert r.status_code == 503
