"""Which files the service reads, with the real ffmpeg, and the environment ffmpeg runs in."""
from __future__ import annotations

import shutil
import subprocess

import pytest
from fastapi import HTTPException

from vexa_transcription import audio

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _tone(folder, name: str, *options: str) -> bytes:
    path = folder / name
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                    *options, str(path)], check=True)
    return path.read_bytes()


@needs_ffmpeg
@pytest.mark.parametrize("through_ffmpeg", [False, True])
@pytest.mark.parametrize("name,options", [
    ("a.wav", ()), ("a.mp3", ()), ("a.flac", ()), ("a.ogg", ("-c:a", "libopus")), ("a.webm", ("-c:a", "libopus")),
    ("a.m4a", ("-c:a", "aac")), ("a.mp4", ("-c:a", "aac")), ("a.aac", ("-c:a", "aac")),
])
def test_each_format_is_read(tmp_path, name, options, through_ffmpeg):
    body = _tone(tmp_path, name, *options)
    if through_ffmpeg:
        samples, rate = audio._through_ffmpeg(body, ValueError("not read directly"))
        assert rate == 16000 and len(samples) / rate == pytest.approx(2.0, abs=0.15)
    else:
        samples = audio.decode(body)
        assert len(samples) / 16000 == pytest.approx(2.0, abs=0.15)
    assert abs(samples).max() > 0.05


@needs_ffmpeg
def test_another_format_is_400(tmp_path):
    with pytest.raises(HTTPException) as refused:
        audio.decode(_tone(tmp_path, "a.avi", "-c:a", "pcm_s16le"))
    assert refused.value.status_code == 400
    assert refused.value.detail.startswith("Failed to decode audio file: ffmpeg failed")


@needs_ffmpeg
def test_an_unreadable_file_is_400_with_the_decoders_own_error():
    with pytest.raises(HTTPException) as refused:
        audio.decode(b"this is not sound" * 40)
    said = refused.value.detail.removeprefix("Failed to decode audio file: ffmpeg failed: ")
    assert said and "ffmpeg version" not in said and "configuration:" not in said


def test_ffmpeg_runs_in_a_small_environment(monkeypatch):
    seen = {}

    def run(_argv, **options):
        seen.update(options["env"])
        raise RuntimeError("no more is needed")

    for name in ("PATH", "HOME", "TMPDIR", "LANG", "EXAMPLE_SETTING"):
        monkeypatch.setenv(name, "/tmp")
    monkeypatch.setattr(audio.subprocess, "run", run)
    with pytest.raises(HTTPException):
        audio._through_ffmpeg(b"", ValueError())
    assert set(seen) == {"PATH", "HOME", "TMPDIR", "LANG"}
