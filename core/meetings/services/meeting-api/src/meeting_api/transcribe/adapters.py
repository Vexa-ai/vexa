"""Production adapters for the transcribe module (#525 C1).

``HttpSttTranscriber`` sends a recording to the deployment's configured backend (the bundled service or a
remote provider like Groq) with the service's one speech client, ``stt_client``. ``master_audio_resolver``
composes the recordings seam (finalize-on-read, #768) into the byte-resolver port
the service flow consumes.
"""
from __future__ import annotations

import asyncio
from typing import Optional

import httpx

from .. import stt_client
from ..stt_client import Backend, Patience, SttError
from .service import TranscribeFault

#: The whole call, waits for a busy backend included: under the gateway's own deadline for this route
#: (660 s), so a caller reads a typed refusal and not the edge's timeout.
TOTAL_SEC = 630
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
    several); the first media file that finalizes to a master wins. None when
    nothing finalizes, recording disabled, or nothing captured.
    """
    from ..recordings.service import finalize_master

    async def resolve(meeting_id: int) -> Optional[bytes]:
        for rec in await repo.get_recordings(meeting_id):
            try:
                key = await finalize_master(
                    repo, storage, meeting_id=meeting_id, recording_id=rec.get("id"),
                    media_type="audio",
                )
                if key is not None:
                    return await storage.get(key)
            except Exception as e:  # noqa: BLE001, a storage fault must be typed, not a 500
                raise TranscribeFault(
                    "unavailable", f"recording storage read failed: {type(e).__name__}",
                ) from e
        return None

    return resolve
