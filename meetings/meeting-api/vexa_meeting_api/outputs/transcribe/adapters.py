"""Production adapters for the transcribe module (#525).

``HttpSttTranscriber`` sends a recording to the deployment's configured backend (the bundled service or a
remote provider like Groq) with the service's one speech client, ``stt_client``. ``master_audio_resolver``
composes the recordings seam (finalize-on-read, #768) into the byte-resolver port
the service flow consumes.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Optional

import httpx

from vexa_meeting_api.machinery.infra import stt_client
from vexa_meeting_api.machinery.infra.stt_client import Backend, Patience, SttError
from vexa_meeting_api.outputs.transcribe.service import TOTAL_SEC, TranscribeFault

#: The caller holds the request open and the file is a whole recording. Only the backend's own "busy" is
#: waited for, a bounded number of times; any other failure is answered at once, and the caller decides
#: whether to send the recording again.
PATIENCE = Patience(request_sec=600, budget_sec=TOTAL_SEC, asks_again=lambda status: status == 503,
                    reconnects=False, longest_pause_sec=15, attempts=21)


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
                 transport: Optional[httpx.AsyncBaseTransport] = None):
        self.base_url = base_url
        self.token = token
        self.model = model
        self._transport = transport

    async def transcribe(self, audio: bytes, *, language: Optional[str] = None) -> dict:
        if not self.base_url:
            raise TranscribeFault(
                "stt_unconfigured", "no transcription backend is configured on this deployment",
            )
        # Some providers read the container off the file name, and a master is WAV or WebM.
        kind = "webm" if audio.startswith(b"\x1a\x45\xdf\xa3") else "wav"
        try:
            async with asyncio.timeout(TOTAL_SEC), httpx.AsyncClient(transport=self._transport) as client:
                return await stt_client.send(
                    client, Backend(self.base_url, self.token, self.model), audio,
                    filename=f"master.{kind}", content_type=f"audio/{kind}", language=language,
                    patience=PATIENCE)
        except SttError as e:
            raise _fault(e) from None
        except TimeoutError:
            raise TranscribeFault(
                "unavailable", f"the recording was not transcribed within {TOTAL_SEC}s",
            ) from None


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
