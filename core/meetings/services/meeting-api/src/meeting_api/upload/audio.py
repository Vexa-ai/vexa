"""An uploaded recording, decoded by ffmpeg and transcribed one window at a time.

ffprobe and ffmpeg read only the containers in ``FORMATS`` over the ``file`` protocol: a manifest or
playlist format would let an upload open other files on this host.
"""
from __future__ import annotations

import asyncio
import io
import json
import math
import subprocess
import time
import wave
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from ..config_preflight import probe_url

SAMPLE_RATE = 16_000
#: Seconds per STT request: the longest chunk the bundled transcription service is sized for.
WINDOW_SEC = 30
STT_PATH = "/v1/audio/transcriptions"
#: How long one window may wait out a busy or unreachable backend before the job fails.
STT_RETRY_BUDGET_SEC = 600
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
        return subprocess.run([tool, *args], check=True, capture_output=True, timeout=timeout).stdout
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


def decode(source: Path, target: Path, max_sec: int) -> float:
    """``source`` as 16 kHz mono s16le PCM in ``target``, cut a second past ``max_sec``; its length in
    seconds."""
    _run("ffmpeg", ["-nostdin", "-v", "error", *_READ, "-i", str(source), "-vn", "-ac", "1",
                    "-ar", str(SAMPLE_RATE), "-t", str(max_sec + 1), "-f", "s16le", "-y", str(target)], 900)
    return target.stat().st_size / 2 / SAMPLE_RATE


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def _trusted(s: dict) -> bool:
    """The bot's always-on low-confidence rule (``core/meetings/modules/whisper/src/confidence.ts``)."""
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
    """The ``Ask`` over the caller's STT backend, one WAV per window, at the ``deferred`` tier so live
    meetings keep their place on a shared backend. 429, 5xx and lost connections are retried after
    ``Retry-After`` until the window has waited ``STT_RETRY_BUDGET_SEC``."""
    endpoint = probe_url(url, STT_PATH)
    headers = {"X-Transcription-Tier": "deferred"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    form = {"model": model or "whisper-1", "response_format": "verbose_json"}
    if language:
        form["language"] = language

    async def ask(pcm: bytes) -> list:
        seconds = len(pcm) / 2 / SAMPLE_RATE
        wav = _wav(pcm.ljust(2 * SAMPLE_RATE, b"\0"))    # a backend may refuse under a second of audio
        waited, attempt = 0.0, 0
        while True:
            sent = time.monotonic()
            try:
                r = await client.post(endpoint, headers=headers, data=form,
                                      files={"file": ("window.wav", wav, "audio/wav")}, timeout=150)
            except httpx.TransportError:
                retry_after = None
            else:
                if r.status_code < 300:
                    try:
                        return _segments(r.json(), seconds, language)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        raise UploadFault("stt", "bad_answer") from None
                if r.status_code != 429 and r.status_code < 500:
                    raise UploadFault("stt", "refused", status=r.status_code)
                retry_after = r.headers.get("retry-after")
            pause = min(max(float(retry_after), 1.0), 60.0) if retry_after and retry_after.isdigit() \
                else min(2.0 ** attempt, 30.0)
            waited += time.monotonic() - sent
            if waited + pause > STT_RETRY_BUDGET_SEC:
                raise UploadFault("stt", "unavailable")
            await sleep(pause)
            waited, attempt = waited + pause, attempt + 1

    return ask
