"""Audio through ffmpeg into 16 kHz PCM, and that PCM transcribed one window at a time: an uploaded
recording, and a bot's recording that transcribe/ works on.

ffprobe and ffmpeg read only the containers in ``FORMATS`` over the ``file`` protocol: a manifest or
playlist format would let an upload open other files on this host.
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from vexa_meeting_api.machinery.infra import stt_client
from vexa_meeting_api.machinery.infra.media_tools import media_tool_env
from vexa_meeting_api.machinery.infra.stt_client import Backend, Patience, SttError

SAMPLE_RATE = 16_000
#: Seconds per STT request: the longest chunk the bundled transcription service is sized for.
WINDOW_SEC = 30
#: A background job over one short window, with nobody waiting for the answer: a rate limit, a fault of the
#: backend and a lost connection are all waited out, for up to ten minutes a window.
PATIENCE = Patience(request_sec=150, budget_sec=600, asks_again=lambda status: status == 429 or status >= 500,
                    reconnects=True, longest_pause_sec=60)
FORMATS = "wav,mp3,flac,ogg,mov,matroska,aac,caf,aiff,asf,amr"
_READ = ["-protocol_whitelist", "file", "-format_whitelist", FORMATS]

#: One window of raw PCM → its segments, ``start``/``end`` in seconds into the window.
Ask = Callable[[bytes], Awaitable[list]]


class UploadFault(RuntimeError):
    """A step of an upload failed: ``source`` (ffmpeg, ffprobe, stt, …) and ``kind``."""

    def __init__(self, source: str, kind: str, **detail) -> None:
        super().__init__(f"{source}: {kind}")
        self.source, self.kind, self.detail = source, kind, detail

    def as_dict(self) -> dict:
        return {"source": self.source, "kind": self.kind, **self.detail}


def _run(tool: str, args: list, timeout: int) -> bytes:
    try:
        return subprocess.run([tool, *args], check=True, capture_output=True, timeout=timeout,
                              env=media_tool_env()).stdout
    except subprocess.TimeoutExpired:
        raise UploadFault(tool, "timeout") from None
    except subprocess.CalledProcessError:
        raise UploadFault(tool, "failed") from None
    except OSError:
        raise UploadFault(tool, "unavailable") from None


def probe(path: Path) -> Optional[float]:
    """Seconds of audio in ``path`` (0.0 when the container does not say), or None when it holds no
    audio stream ffprobe may read."""
    try:
        info = json.loads(_run("ffprobe", ["-v", "error", *_READ, "-select_streams", "a", "-show_entries",
                                           "stream=codec_type:format=duration", "-of", "json", str(path)], 30))
    except UploadFault as fault:
        if fault.kind == "failed":
            return None
        raise
    if not info.get("streams"):
        return None
    try:
        duration = float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        return 0.0
    return duration if math.isfinite(duration) and duration > 0 else 0.0


def decode(source: Path, target: Path, max_sec: int, timeout: int = 900) -> float:
    """``source`` as 16 kHz mono s16le PCM in ``target``, cut a second past ``max_sec``; its length in
    seconds. ffmpeg is stopped after ``timeout`` seconds."""
    _run("ffmpeg", ["-nostdin", "-v", "error", *_READ, "-i", str(source), "-vn", "-ac", "1",
                    "-ar", str(SAMPLE_RATE), "-t", str(max_sec + 1), "-f", "s16le", "-y", str(target)], timeout)
    return target.stat().st_size / 2 / SAMPLE_RATE


def cut(source: Path, target: Path, start: float, seconds: float) -> float:
    """``seconds`` of ``source`` from ``start`` on, as ``decode`` writes it; how many of them it held."""
    _run("ffmpeg", ["-nostdin", "-v", "error", *_READ, "-ss", f"{start:.3f}", "-i", str(source), "-vn", "-ac", "1",
                    "-ar", str(SAMPLE_RATE), "-t", f"{seconds:.3f}", "-f", "s16le", "-y", str(target)], 900)
    return target.stat().st_size / 2 / SAMPLE_RATE


def as_wav(pcm: bytes) -> bytes:
    """16 kHz mono s16le PCM as a WAV file."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def _trusted(s: dict) -> bool:
    """The bot's always-on low-confidence rule (``meetings/bot/modules/whisper/src/confidence.ts``)."""
    lp, ns, cr = s.get("avg_logprob"), s.get("no_speech_prob"), s.get("compression_ratio")
    return not ((ns is not None and lp is not None and ns > 0.6 and lp < -1.0)
                or (cr is not None and cr > 2.4) or (lp is not None and lp < -1.3))


async def transcribe(pcm_path: Path, ask: Ask) -> list:
    """``[{start, end, text, language}]`` over the whole file, in seconds from its start.

    A window that ends before the file does keeps all but its last segment, and the next window
    starts where that segment did, so a word cut at the window's edge is transcribed again whole.
    """
    window = WINDOW_SEC * SAMPLE_RATE
    segments: list = []
    with open(pcm_path, "rb") as f:
        total = f.seek(0, 2) // 2
        pos = 0
        while pos < total:
            f.seek(pos * 2)
            pcm = f.read(window * 2)
            got = await ask(pcm)
            advance = len(pcm) // 2
            if pos + advance < total and len(got) > 1:
                cut = int(got[-1]["start"] * SAMPLE_RATE)
                if advance // 2 <= cut < advance:
                    got, advance = got[:-1], cut
            offset = pos / SAMPLE_RATE
            segments += [{"start": offset + s["start"], "end": offset + s["end"], "text": s["text"],
                          "language": s.get("language")} for s in got if s["text"].strip() and _trusted(s)]
            pos += advance
    return segments


def _segments(body: dict, seconds: float, language: Optional[str]) -> list:
    """An STT answer as segments; a backend that answers only ``text`` gets one for the window."""
    lang = body.get("language") or language
    if body.get("segments"):
        return [{**s, "start": float(s["start"]), "end": float(s["end"]), "text": s.get("text") or "",
                 "language": lang} for s in body["segments"]]
    return [{"start": 0.0, "end": seconds, "text": body.get("text") or "", "language": lang}]


def asker(client: httpx.AsyncClient, url: str, token: Optional[str], model: Optional[str],
          language: Optional[str], sleep=asyncio.sleep) -> Ask:
    """The ``Ask`` over the caller's STT backend, one WAV per window."""
    backend = Backend(url, token, model)

    async def ask(pcm: bytes) -> list:
        wav = as_wav(pcm.ljust(2 * SAMPLE_RATE, b"\0"))    # a backend may refuse under a second of audio
        try:
            body = await stt_client.send(client, backend, wav, filename="window.wav", content_type="audio/wav",
                                         language=language, patience=PATIENCE, sleep=sleep)
            return _segments(body, len(pcm) / 2 / SAMPLE_RATE, language)
        except SttError as e:
            raise UploadFault("stt", e.kind, **({"status": e.status} if e.kind == "refused" else {})) from None
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UploadFault("stt", "bad_answer") from None

    return ask
