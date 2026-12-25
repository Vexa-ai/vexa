"""Production adapters for the transcribe module (#525).

``HttpSttTranscriber`` sends a recording to the deployment's configured backend (the bundled service or a
remote provider like Groq) with the service's one speech client, ``stt_client``, one window at a time.
``master_audio_resolver`` composes the recordings seam (finalize-on-read, #768) into the byte-resolver port
the service flow consumes.
"""
from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx

from vexa_meeting_api.machinery.infra import stt_client
from vexa_meeting_api.machinery.infra.stt_client import Backend, Patience, SttError
from vexa_meeting_api.outputs.transcribe.service import TOTAL_SEC, TranscribeFault, normalize_language
from vexa_meeting_api.outputs.upload import audio as upload_audio
from vexa_meeting_api.outputs.upload.audio import SAMPLE_RATE, WINDOW_SEC, UploadFault

#: The caller holds the request open while every window of the recording is sent. Only the backend's own "busy"
#: and its rate limit (a recording is many requests) are waited for, a bounded number of times; any other failure
#: is answered at once, and the caller decides whether to send the recording again.
PATIENCE = Patience(request_sec=600, budget_sec=TOTAL_SEC, asks_again=lambda status: status in (429, 503),
                    reconnects=False, longest_pause_sec=15, attempts=21)
#: A recording is read up to this length, as an upload is.
LONGEST_SEC = 4 * 3600

#: A master (WAV or WebM) → ``target`` as 16 kHz mono s16le PCM.
Decode = Callable[[bytes, Path], Awaitable[None]]


async def decode_master(master: bytes, target: Path) -> None:
    """The master through ffmpeg, on a thread. A file ffmpeg cannot read is no recording to transcribe. ffmpeg
    is stopped once the run's own time is over, so it does not go on after the run has been answered."""
    def run() -> None:
        source = target.with_name("master")
        source.write_bytes(master)
        try:
            upload_audio.decode(source, target, LONGEST_SEC, timeout=TOTAL_SEC)
        finally:
            source.unlink(missing_ok=True)

    try:
        await asyncio.to_thread(run)
    except UploadFault as e:
        if e.kind == "failed":
            raise TranscribeFault("no_recording", "the recording could not be decoded") from None
        raise TranscribeFault("unavailable", f"the recording could not be decoded: {e.source} {e.kind}") from None


def _fault(e: SttError) -> TranscribeFault:
    if e.kind == "unavailable":
        return TranscribeFault("unavailable", f"transcription backend unreachable: {e.lost}" if e.lost
                               else "transcription backend busy, retries exhausted", status=e.status)
    if e.kind == "bad_answer":
        detail = "the transcription backend's answer is not a JSON object"
    elif e.status in (401, 403):
        detail = "the transcription backend refused this deployment's credentials"
    else:
        detail = f"the transcription backend answered {e.status}" + (f" ({e.code})" if e.code else "")
    return TranscribeFault("provider_rejected", detail, status=e.status, provider_code=e.code)


class HttpSttTranscriber:
    """The ``SttTranscriber`` port over ``stt_client``."""

    def __init__(self, base_url: Optional[str], *, token: Optional[str] = None, model: str = "whisper-1",
                 transport: Optional[httpx.AsyncBaseTransport] = None, decode: Decode = decode_master):
        self.base_url = base_url
        self.token = token
        self.model = model
        self._transport = transport
        self._decode = decode

    async def transcribe(self, audio: bytes, *, language: Optional[str] = None) -> dict:
        if not self.base_url:
            raise TranscribeFault(
                "stt_unconfigured", "no transcription backend is configured on this deployment",
            )
        backend = Backend(self.base_url, self.token, self.model)
        try:
            async with asyncio.timeout(TOTAL_SEC), httpx.AsyncClient(transport=self._transport) as client:
                async def ask(wav: bytes, heard: Optional[str]) -> dict:
                    return await stt_client.send(client, backend, wav, filename="window.wav",
                                                 content_type="audio/wav", language=heard, patience=PATIENCE)

                with tempfile.TemporaryDirectory() as folder:
                    pcm = Path(folder, "master.pcm")
                    await self._decode(audio, pcm)
                    return await by_windows(pcm, ask, language)
        except SttError as e:
            raise _fault(e) from None
        except TimeoutError:
            raise TranscribeFault(
                "unavailable", f"the recording was not transcribed within {TOTAL_SEC}s",
            ) from None


async def by_windows(pcm: Path, ask: Callable[[bytes, Optional[str]], Awaitable[dict]],
                     language: Optional[str] = None) -> dict:
    """The answers for every ``WINDOW_SEC`` of ``pcm`` as one: the segments in seconds from its start, and the
    first language a window named. The bundled service is sized for windows of this length, and a whole
    recording would pass its time limit for one request.

    Each window is asked in ``language``; when that is None, in the first language a window was heard in, so
    the recording is heard in one language as it was when it went whole. When a window that ends before the
    recording does has more than one segment and its last one starts in the window's second half, that
    segment is left out and the next window starts where it did, so a word cut at the edge is heard whole.
    Otherwise the next window starts where this one ended. An answer without a list of segments is returned
    as it is."""
    window = WINDOW_SEC * SAMPLE_RATE
    segments: list = []
    heard = None
    with open(pcm, "rb") as f:
        total = f.seek(0, 2) // 2
        pos = 0
        while pos < total:
            f.seek(pos * 2)
            chunk = f.read(window * 2)
            # A backend may refuse under a second of audio.
            answer = await ask(upload_audio.as_wav(chunk.ljust(2 * SAMPLE_RATE, b"\0")),
                               language or normalize_language(heard))
            got = answer.get("segments")
            if not isinstance(got, list):
                return answer
            advance = len(chunk) // 2
            if pos + advance < total and len(got) > 1:
                cut = int(_seconds(got[-1], "start", -1.0) * SAMPLE_RATE)
                if advance // 2 <= cut < advance:
                    got, advance = got[:-1], cut
            offset = pos / SAMPLE_RATE
            segments += [_later(s, offset) for s in got]
            heard = heard or answer.get("language")
            pos += advance
    return {"segments": segments, "language": heard}


def _seconds(segment, key: str, otherwise: float) -> float:
    try:
        return float(segment[key])
    except (KeyError, TypeError, ValueError):
        return otherwise


def _later(segment, offset: float):
    """``segment`` ``offset`` seconds later; one without readable times is left for the caller to drop."""
    if not isinstance(segment, dict):
        return segment
    try:
        return {**segment, "start": float(segment["start"]) + offset, "end": float(segment["end"]) + offset}
    except (KeyError, TypeError, ValueError):
        return segment


def transcriber_for(url: Optional[str], token: Optional[str], model: Optional[str],
                    owned: bool) -> HttpSttTranscriber:
    """The transcriber over the backend a caller's bots would use. A person's own endpoint is not
    called from here: only a backend this deployment operates."""
    if url and not owned:
        raise TranscribeFault(
            "own_backend", "recordings are transcribed only by this deployment's backend, and your "
                           "bots use your own",
        )
    return HttpSttTranscriber(url, token=token, model=model or "whisper-1")


def master_audio_resolver(repo, storage):
    """recordings seam → the service's byte-resolver port.

    Finalize-on-read over every recording of the meeting (a meeting can carry
    several); the first media file that finalizes to a master wins, and one whose
    chunks cannot be put together is passed over. None when nothing finalizes,
    recording disabled, or nothing captured; ``no_recording`` when every recording
    that has audio cannot be put together. A recording its owner is deleting is not
    read.
    """
    from vexa_meeting_api.outputs.recordings.codec import InvalidRecordingChunk
    from vexa_meeting_api.outputs.recordings.finalize import finalize_master

    async def resolve(meeting_id: int) -> Optional[bytes]:
        broken: Optional[InvalidRecordingChunk] = None
        for rec in await repo.get_recordings(meeting_id):
            if rec.get("deletion_pending"):
                continue
            try:
                key = await finalize_master(
                    repo, storage, meeting_id=meeting_id, recording_id=rec.get("id"),
                    media_type="audio",
                )
                if key is not None:
                    return await storage.get(key)
            except InvalidRecordingChunk as e:
                broken = e
            except Exception as e:  # noqa: BLE001, a storage fault must be typed, not a 500
                raise TranscribeFault(
                    "unavailable", f"recording storage read failed: {type(e).__name__}",
                ) from e
        if broken is not None:
            raise _unassemblable(meeting_id) from broken
        return None

    return resolve


def _unassemblable(meeting_id: int) -> TranscribeFault:
    """A recording whose chunks cannot be put together is no recording to transcribe: asking again
    gives the same answer, so it is not reported as a service that is away."""
    return TranscribeFault("no_recording", f"a recording of meeting {meeting_id} cannot be assembled")


def every_master_resolver(repo, storage):
    """recordings seam → the ``EveryMaster`` port. A meeting whose bot was sent again has several
    recordings; one that cannot be read fails the run, since its words would be missing from the
    transcript that replaces the old one."""
    from vexa_meeting_api.outputs.recordings.codec import InvalidRecordingChunk
    from vexa_meeting_api.outputs.recordings.finalize import finalize_master

    async def resolve(meeting_id: int):
        recordings = []
        for rec in await repo.get_recordings(meeting_id):
            audio = next((m for m in rec.get("media_files") or [] if m.get("type") == "audio"), None)
            if audio is not None and not rec.get("deletion_pending"):
                recordings.append((rec, audio))
        starts, on_the_bots_clock = _start_times(recordings)
        first = min(starts, default=0.0)
        for start, (rec, _) in sorted(zip(starts, recordings), key=lambda pair: pair[0]):
            try:
                key = await finalize_master(
                    repo, storage, meeting_id=meeting_id, recording_id=rec.get("id"), media_type="audio",
                )
                master = await storage.get(key) if key is not None else None
            except InvalidRecordingChunk as e:
                raise _unassemblable(meeting_id) from e
            except Exception as e:  # noqa: BLE001, a storage fault must be typed, not a 500
                raise TranscribeFault(
                    "unavailable", f"recording storage read failed: {type(e).__name__}",
                ) from e
            if master is None:
                raise TranscribeFault("no_recording", f"a recording of meeting {meeting_id} cannot be read")
            yield start - first, first if on_the_bots_clock else None, master
        if not recordings:
            raise TranscribeFault("no_recording", f"meeting {meeting_id} has no audio recording")

    return resolve


def _start_times(recordings) -> "tuple[list[float], bool]":
    """When each recording started, in epoch seconds, all read off one clock: the bot's capture clock,
    or the first upload where any recording lacks it. Whether it was the bot's clock is told: an upload is
    later than the sound in it, which is good enough for an order and not for naming a speaker."""
    captured = [audio.get("capture_started_at_ms") for _, audio in recordings]
    if all(captured):
        return [ms / 1000 for ms in captured], True
    if len(recordings) == 1:
        return [0.0], False
    return [datetime.fromisoformat(rec["created_at"].replace("Z", "+00:00")).timestamp()
            for rec, _ in recordings], False
