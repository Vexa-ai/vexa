"""Remux a completed WebM into a seekable container, without re-encoding its media; join the parts of
one whose recorder was restarted.

A failure is a typed fault, :class:`MediaMetadataFault` — ``source`` is the tool that failed,
``kind`` what went wrong — logged as ``recording_metadata_fault`` before it is raised. Neither the
log nor the exception carries subprocess output or recording content.
"""
import json
import math
import subprocess
import tempfile
from pathlib import Path

from vexa_meeting_api.machinery.infra.logs import log_event


class MediaMetadataFault(RuntimeError):
    """The master could not be made seekable.

    ``source``: ``ffmpeg`` (the remux) or ``ffprobe`` (the duration probe). ``kind``:
    ``unavailable`` (the tool is not installed or cannot start) · ``timeout`` · ``failed`` (it ran
    and exited non-zero, or wrote no output) · ``invalid_duration`` (the probe answered, but with no
    positive, finite duration)."""

    def __init__(self, source: str, kind: str) -> None:
        super().__init__(f"Recording metadata finalization failed ({source}: {kind})")
        self.source = source
        self.kind = kind


def _fault(source: str, kind: str) -> MediaMetadataFault:
    log_event("recording_metadata_fault", audience="operator", level="warning",
              span="recordings.finalize", fields={"source": source, "kind": kind})
    return MediaMetadataFault(source, kind)


def _run(source: str, argv: list, *, timeout: int, stdout) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, check=True, stdout=stdout, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise _fault(source, "timeout") from None
    except subprocess.CalledProcessError:
        raise _fault(source, "failed") from None
    except OSError:
        raise _fault(source, "unavailable") from None


def seekable_webm(data: bytes) -> tuple[bytes, float]:
    with tempfile.TemporaryDirectory(prefix="vexa-media-") as directory:
        source, target = Path(directory) / "source.webm", Path(directory) / "master.webm"
        source.write_bytes(data)
        # Restrict protocols: a recording is local media, never a network playlist.
        _run("ffmpeg", ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                        "-i", str(source), "-map", "0", "-c", "copy", "-y", str(target)],
             timeout=120, stdout=subprocess.DEVNULL)
        probe = _run("ffprobe", ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                 "-of", "json", str(target)], timeout=30, stdout=subprocess.PIPE)
        try:
            duration = float(json.loads(probe.stdout)["format"]["duration"])
        except (ValueError, KeyError, TypeError):
            raise _fault("ffprobe", "invalid_duration") from None
        if not math.isfinite(duration) or duration <= 0:
            raise _fault("ffprobe", "invalid_duration")
        try:
            return target.read_bytes(), duration
        except OSError:
            raise _fault("ffmpeg", "failed") from None


def _silence(target: Path, seconds: float, channels: int) -> None:
    _run("ffmpeg", ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                    "-i", f"anullsrc=r=48000:cl={'stereo' if channels == 2 else 'mono'}",
                    "-t", f"{seconds:.3f}", "-c:a", "libopus", "-b:a", "16k", "-y", str(target)],
         timeout=120, stdout=subprocess.DEVNULL)


def _channels(source: Path) -> int:
    probe = _run("ffprobe", ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                             "stream=channels", "-of", "json", str(source)],
                 timeout=30, stdout=subprocess.PIPE)
    try:
        return int(json.loads(probe.stdout)["streams"][0]["channels"])
    except (ValueError, KeyError, TypeError, IndexError):
        return 1


def join_webm_parts(parts: list) -> tuple[bytes, float, list]:
    """One seekable WebM from the audio parts of a recording whose recorder was restarted.

    ``parts`` is ``[(webm bytes, offset_seconds)]`` in order; each part's own clock starts at zero and
    its offset is where it belongs in the recording. The time between two parts becomes silence, so a
    position in the result is a position in the meeting. Nothing recorded is re-encoded.

    Returns ``(bytes, duration, unreadable)``. A part ffmpeg cannot read is left out rather than
    losing the rest, and described in ``unreadable`` in the shape of a recording's ``gaps``; when no
    part can be read, the fault is raised.
    """
    with tempfile.TemporaryDirectory(prefix="vexa-media-") as directory:
        root = Path(directory)
        pieces, unreadable, cursor, channels, fault = [], [], 0.0, None, None
        for index, (data, offset) in enumerate(parts):
            try:
                body, duration = seekable_webm(data)
            except MediaMetadataFault as e:
                if e.kind not in ("failed", "invalid_duration"):
                    raise
                fault = e
                start = int(offset * 1000)
                end = int(parts[index + 1][1] * 1000) if index + 1 < len(parts) else start + 1000
                unreadable.append({"start_ms": start, "end_ms": max(end, start + 1), "reason": "part_unreadable"})
                continue
            piece = root / f"part{index}.webm"
            piece.write_bytes(body)
            channels = channels or _channels(piece)
            if offset - cursor > 0.02:
                gap = root / f"gap{index}.webm"
                _silence(gap, offset - cursor, channels)
                pieces.append(gap)
                cursor = offset
            pieces.append(piece)
            cursor += duration
        if not pieces:
            raise fault or _fault("ffmpeg", "failed")
        listing = root / "parts.txt"
        listing.write_text("".join(f"file '{piece.name}'\n" for piece in pieces))
        joined = root / "joined.webm"
        _run("ffmpeg", ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
                        "-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:a", "-c", "copy",
                        "-y", str(joined)], timeout=120, stdout=subprocess.DEVNULL)
        body, duration = seekable_webm(joined.read_bytes())
        return body, duration, unreadable
