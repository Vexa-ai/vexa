"""Silence stretches of one sound file with ffmpeg, and check the result.

The file is decoded, the samples of the stretches are set to zero, and the whole is encoded again, piece by piece, so
memory does not grow with its length. The zeros are written before the encoder sees the sound, so nothing of the voice
can be in what it writes. A failure is ``MediaMetadataFault``, as for any other work on a recording's file.
"""
from __future__ import annotations

import subprocess
import tempfile
from array import array
from dataclasses import dataclass
from pathlib import Path
from threading import Timer
from typing import Callable, Iterable, Iterator

from vexa_meeting_api.machinery.infra.media_tools import media_tool_env
from vexa_meeting_api.outputs.recordings.media_metadata import _channels, _fault, read_as

RATE = 48_000
#: Decoding once, or decoding and encoding together, may take this long. Two hours of speech take a minute or two.
STEP_TIMEOUT_S = 900
_PIECE = 1 << 20

#: The loudness of a file is looked at in windows of this length, in mono at 8 kHz.
WINDOW_MS = 100
_WINDOW_BYTES = 8 * WINDOW_MS * 2
#: The loudest a silenced window may be, of 32767: 60 dB below full scale. An encoder does not give back exact zeros.
QUIET = 33
#: How far the length of the new file may be from the old one's.
LENGTH_SLACK_MS = 150


@dataclass
class Silenced:
    data: bytes
    duration_ms: int
    spans: dict     # plan.spans: what was silenced and what was kept


def silence_audio(data: bytes, media_format: str, spans_for: Callable[[int], dict]) -> Silenced:
    """``data`` with the stretches ``spans_for(duration_ms)["silence"]`` silenced, in the same format. What
    ``spans_for`` raises goes through."""
    with tempfile.TemporaryDirectory(prefix="vexa-silence-") as directory:
        source, target = Path(directory) / f"source.{media_format}", Path(directory) / f"silenced.{media_format}"
        source.write_bytes(data)
        del data
        before = loudness(source)
        duration_ms = len(before) * WINDOW_MS
        spans = spans_for(duration_ms)
        channels = min(2, max(1, _channels(source)))
        _pump(_decode(source, RATE, channels), _encode(target, media_format, channels),
              lambda pieces: silenced_samples(pieces, spans["silence"], rate=RATE, channels=channels))
        check(before, loudness(target), spans)
        return Silenced(target.read_bytes(), duration_ms, spans)


def silenced_samples(pieces: Iterable[bytes], silence: list, *, rate: int, channels: int) -> Iterator[bytes]:
    """16-bit samples, of which those in ``silence`` (sorted, ``[[start_ms, end_ms]]``) are zeros."""
    frame = 2 * channels
    # A stretch begins at the sample before its start and ends at the one after its end.
    spans = [(start * rate // 1000 * frame, -(-end * rate // 1000) * frame) for start, end in silence]
    at, first = 0, 0
    for piece in pieces:
        out, end = bytearray(piece), at + len(piece)
        while first < len(spans) and spans[first][1] <= at:
            first += 1
        for a, b in spans[first:]:
            if a >= end:
                break
            a, b = max(a, at) - at, min(b, end) - at
            out[a:b] = bytes(b - a)
        yield bytes(out)
        at = end


def loudness(path: Path) -> list:
    """The loudest sample of each ``WINDOW_MS`` of the file."""
    out: list = []

    def windows(pieces):
        rest = b""
        for piece in pieces:
            rest += piece
            whole = len(rest) - len(rest) % _WINDOW_BYTES
            out.extend(_peak(rest[i:i + _WINDOW_BYTES]) for i in range(0, whole, _WINDOW_BYTES))
            rest = rest[whole:]
        if len(rest) > 1:
            out.append(_peak(rest[:len(rest) - len(rest) % 2]))
        return ()

    _pump(_decode(path, 8_000, 1), None, windows)
    if not out:
        raise _fault("ffmpeg", "failed")
    return out


def _peak(samples: bytes) -> int:
    values = array("h", samples)
    return max(max(values), -min(values))


def check(before: list, after: list, spans: dict) -> None:
    """Raise unless the new file is as long as the old one, silent where it has to be and not where the old one had
    sound to keep. The windows at the edges of a stretch are not judged: an encoder blurs them by some milliseconds."""
    if abs(len(before) - len(after)) * WINDOW_MS > LENGTH_SLACK_MS:
        raise _fault("ffmpeg", "wrong_length")
    if _loudest(after, spans["silence"]) > QUIET:
        raise _fault("ffmpeg", "not_silent")
    kept = _loudest(before, spans["keep"])
    if kept > 10 * QUIET and _loudest(after, spans["keep"]) < kept / 4:
        raise _fault("ffmpeg", "kept_sound_lost")


def _loudest(windows: list, stretches: list) -> int:
    found = [windows[i] for start, end in stretches
             for i in range(-(-start // WINDOW_MS) + 1, min(end // WINDOW_MS - 1, len(windows)))]
    return max(found, default=0)


def _decode(path: Path, rate: int, channels: int) -> list:
    # aresample puts silence where the file's own times jump, so a sample's number is its time.
    return ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *read_as(path), "-i", str(path),
            "-map", "0:a:0", "-af", "aresample=async=1:first_pts=0", "-ac", str(channels), "-ar", str(rate),
            "-f", "s16le", "pipe:1"]


def _encode(path: Path, media_format: str, channels: int) -> list:
    codec = ["-c:a", "libopus", "-b:a", "128k"] if media_format == "webm" else ["-c:a", "pcm_s16le"]
    return ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "pipe", "-f", "s16le", "-ar", str(RATE),
            "-ac", str(channels), "-i", "pipe:0", *codec, "-map_metadata", "-1", "-f", media_format, "-y", str(path)]


def _pump(source: list, sink: "list | None", change: Callable) -> None:
    """Run ``source``, pass what it writes through ``change`` and, when there is one, on to ``sink``."""
    running, late = [], []
    timer = Timer(STEP_TIMEOUT_S, lambda: (late.append(True), [p.kill() for p in running]))
    try:
        try:
            read = subprocess.Popen(source, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    env=media_tool_env())
            running.append(read)
            if sink is not None:
                running.append(subprocess.Popen(sink, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                                stderr=subprocess.DEVNULL, env=media_tool_env()))
        except OSError:
            raise _fault("ffmpeg", "unavailable") from None
        timer.start()
        broken = False
        try:
            for piece in change(iter(lambda: read.stdout.read(_PIECE), b"")):
                running[-1].stdin.write(piece)
            if sink is not None:
                running[-1].stdin.close()
        except BrokenPipeError:
            broken = True
            read.kill()
        ended = [p.wait() for p in running]
        if late:
            raise _fault("ffmpeg", "timeout")
        if broken or any(ended):
            raise _fault("ffmpeg", "failed")
    finally:
        timer.cancel()
        for process in running:
            if process.poll() is None:
                process.kill()
                process.wait()
            for pipe in (process.stdin, process.stdout):
                if pipe is not None:
                    try:
                        pipe.close()
                    except BrokenPipeError:
                        pass
