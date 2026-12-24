"""The sound itself: tones made here, silenced in part, and measured afterwards."""
from __future__ import annotations

import io
import math
import shutil
import wave
from array import array

import pytest

from vexa_meeting_api.outputs.recordings.errors import MediaMetadataFault
from vexa_meeting_api.outputs.recordings.media_metadata import seekable_webm
from vexa_meeting_api.outputs.silence import cut

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                  reason="needs ffmpeg and ffprobe; the meeting-api image has them")


def tone(seconds: float, *, rate=48_000, channels=1, hz=440, loud=12_000) -> bytes:
    samples = array("h")
    for i in range(int(seconds * rate)):
        samples.extend([int(loud * math.sin(2 * math.pi * hz * i / rate))] * channels)
    return samples.tobytes()


def wav(samples: bytes, *, rate=48_000, channels=1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(channels), f.setsampwidth(2), f.setframerate(rate)
        f.writeframes(samples)
    return out.getvalue()


def spans(silence):
    def of(duration_ms):
        keep, at = [], 0
        for start, end in silence:
            keep.append([at, start])
            at = end
        return {"silence": silence, "keep": [k for k in [*keep, [at, duration_ms]] if k[1] > k[0]]}
    return of


@pytest.mark.parametrize("piece", [1, 7, 1000, 1 << 20])
@pytest.mark.parametrize("channels", [1, 2])
def test_the_samples_of_a_stretch_are_zero_and_no_other_changes(piece, channels):
    rate, frame = 1000, 2 * channels
    before = array("h", [7] * 100 * channels).tobytes()
    pieces = [before[i:i + piece] for i in range(0, len(before), piece)]
    after = b"".join(cut.silenced_samples(pieces, [[0, 3], [10, 20], [95, 400]], rate=rate, channels=channels))
    assert len(after) == len(before)
    silent = {*range(0, 3), *range(10, 20), *range(95, 100)}
    for i in range(100):
        assert after[i * frame:(i + 1) * frame] == (b"\0" * frame if i in silent else before[i * frame:(i + 1) * frame]), i


def test_a_stretch_between_two_samples_takes_both():
    after = array("h", b"".join(cut.silenced_samples([array("h", [7] * 10).tobytes()], [[1, 2]], rate=1500, channels=1)))
    assert list(after) == [7, 0, 0, *[7] * 7]


@needs_ffmpeg
@pytest.mark.parametrize("rate,channels", [(48_000, 1), (16_000, 1), (44_100, 2)])
def test_a_wav_is_silent_where_it_was_asked_and_as_long_as_before(rate, channels, tmp_path):
    done = cut.silence_audio(wav(tone(6, rate=rate, channels=channels), rate=rate, channels=channels), "wav",
                             spans([[2_000, 4_000]]))
    assert done.duration_ms == pytest.approx(6_000, abs=100) and done.data[:4] == b"RIFF"
    (tmp_path / "out.wav").write_bytes(done.data)
    loud = cut.loudness(tmp_path / "out.wav")
    assert max(loud[21:39]) == 0 and min(loud[1:19]) > 5_000 and min(loud[41:59]) > 5_000


@needs_ffmpeg
def test_a_webm_is_silent_there_and_can_still_be_seeked(tmp_path):
    import subprocess

    (tmp_path / "tone.wav").write_bytes(wav(tone(6)))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / "tone.wav"), "-c:a", "libopus", "-f", "webm",
                          "pipe:1"], check=True, capture_output=True).stdout
    done = cut.silence_audio(seekable_webm(raw)[0], "webm", spans([[2_000, 4_000], [5_000, 6_100]]))
    _, duration = seekable_webm(done.data)
    assert duration == pytest.approx(6, abs=0.1)
    (tmp_path / "out.webm").write_bytes(done.data)
    loud = cut.loudness(tmp_path / "out.webm")
    assert max(loud[21:39]) <= cut.QUIET and max(loud[51:59]) <= cut.QUIET
    assert min(loud[1:19]) > 5_000 and min(loud[41:49]) > 5_000


@needs_ffmpeg
def test_the_sound_after_a_hole_in_the_files_times_is_found_at_its_own_time(tmp_path):
    """A recorder that heard nothing for a second writes nothing for it: the next sound keeps its time."""
    import subprocess

    for name, seconds in (("first", 1), ("second", 3)):
        (tmp_path / f"{name}.wav").write_bytes(wav(tone(seconds)))
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(tmp_path / f"{name}.wav"), "-c:a", "libopus",
                        str(tmp_path / f"{name}.webm")], check=True)
    # The second begins at 3 s: the file has no packet between 1 s and 3 s.
    (tmp_path / "list.txt").write_text("file 'first.webm'\nduration 3\nfile 'second.webm'\n")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "concat", "-i", str(tmp_path / "list.txt"), "-c", "copy",
                    str(tmp_path / "hole.webm")], check=True)
    done = cut.silence_audio((tmp_path / "hole.webm").read_bytes(), "webm", spans([[4_000, 5_000]]))
    assert done.duration_ms == pytest.approx(6_000, abs=200)
    (tmp_path / "out.webm").write_bytes(done.data)
    loud = cut.loudness(tmp_path / "out.webm")
    assert max(loud[12:28]) <= cut.QUIET and max(loud[42:48]) <= cut.QUIET and min(loud[32:38]) > 5_000


@needs_ffmpeg
def test_a_file_that_is_no_sound_is_a_fault():
    with pytest.raises(MediaMetadataFault):
        cut.silence_audio(b"not a recording", "webm", spans([]))


@needs_ffmpeg
@pytest.mark.parametrize("media_format", ["webm", "wav"])
def test_a_list_of_other_files_is_not_opened_as_a_recording(media_format, tmp_path):
    (tmp_path / "other.wav").write_bytes(wav(tone(1)))
    listing = f"ffconcat version 1.0\nfile {tmp_path / 'other.wav'}\n".encode()
    with pytest.raises(MediaMetadataFault):
        cut.silence_audio(listing, media_format, spans([]))


def test_a_result_that_is_not_what_was_asked_is_refused():
    before, there = [9_000] * 60, {"silence": [[2_000, 4_000]], "keep": [[0, 2_000], [4_000, 6_000]]}
    good = [9_000] * 20 + [0] * 20 + [9_000] * 20
    cut.check(before, good, there)
    for after, kind in ((before, "not_silent"), (good[:50], "wrong_length"), ([0] * 60, "kept_sound_lost")):
        with pytest.raises(MediaMetadataFault) as fault:
            cut.check(before, after, there)
        assert fault.value.kind == kind


def test_without_the_tool_it_is_a_fault(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(MediaMetadataFault) as fault:
        cut.silence_audio(b"x", "webm", spans([]))
    assert fault.value.kind == "unavailable"
