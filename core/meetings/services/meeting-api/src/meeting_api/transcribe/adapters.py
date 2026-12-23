"""Production adapters for the transcribe module (#525 C1).

``HttpSttTranscriber`` speaks the OpenAI-compatible ``POST /v1/audio/transcriptions``
contract, the single ASR seam (#437 ruling), against the deployment's configured
backend (bundled unit or a remote provider like Groq). ``master_audio_resolver``
composes the recordings seam (finalize-on-read, #768) into the byte-resolver port
the service flow consumes.
"""
from __future__ import annotations

import asyncio
from typing import Optional

import httpx

from ..config_preflight import probe_url
from .service import TranscribeFault

_ENDPOINT_PATH = "/v1/audio/transcriptions"
#: The whole call, waits for a busy backend included: under the gateway's own deadline for this route
#: (660 s), so a caller reads a typed refusal and not the edge's timeout.
TOTAL_SEC = 630


def _provider_fault(resp: httpx.Response) -> TranscribeFault:
    """An HTTP error response → a typed fault carrying the provider's own words.

    Understands both the Groq/OpenAI error envelope ({"error": {message, code}})
    and the bundled service's FastAPI shape ({"detail": ...}). The message travels
    with the fault: an operator must see WHY, not 0.10's generic
    "Transcription service error: 404" (#355 defect 1).
    """
    code: Optional[str] = None
    if resp.status_code in (401, 403):
        # The deployment's credential, not the caller's: a provider may quote part of it back.
        return TranscribeFault(
            "provider_rejected", "the transcription backend refused this deployment's credentials",
            status=resp.status_code,
        )
    try:
        body = resp.json()
        err = body.get("error")
        if isinstance(err, dict):
            code = err.get("code")
            message = err.get("message") or str(err)
        else:
            message = str(body.get("detail") or resp.text)
    except Exception:  # noqa: BLE001, a non-JSON error body still surfaces verbatim
        message = resp.text
    return TranscribeFault(
        "provider_rejected", message, status=resp.status_code, provider_code=code,
    )


class HttpSttTranscriber:
    """The deferred-tier STT client over httpx.

    Sends the resolved model id + ``response_format=verbose_json`` +
    ``transcription_tier=deferred`` (#355 defects 1+2, the deferred capacity tier),
    and loops on 503 honoring Retry-After, the bundled service fails fast when
    busy, so a deferred caller waits its turn.
    """

    def __init__(
        self,
        base_url: Optional[str],
        *,
        token: Optional[str] = None,
        model: str = "whisper-1",
        transport: Optional[httpx.AsyncBaseTransport] = None,
        max_busy_retries: int = 20,
    ):
        self.base_url = base_url
        self.token = token
        self.model = model
        self._transport = transport
        self._max_busy_retries = max_busy_retries

    async def transcribe(self, audio: bytes, *, language: Optional[str] = None) -> dict:
        if not self.base_url:
            raise TranscribeFault(
                "stt_unconfigured", "no transcription backend is configured on this deployment",
            )
        data = {
            "model": self.model,
            "response_format": "verbose_json",
        }
        if language:
            data["language"] = language
        # Some providers read the container off the file name, and a master is WAV or WebM.
        webm = audio.startswith(b"\x1a\x45\xdf\xa3")
        files = {"file": ("master.webm", audio, "audio/webm") if webm
                 else ("master.wav", audio, "audio/wav")}
        # The tier travels as the X-Transcription-Tier HEADER (the bundled service's alias),
        # never a form field: a strict remote OpenAI-compatible provider 400s unknown
        # multipart fields, and remote providers ignore unknown headers safely.
        headers = {"X-Transcription-Tier": "deferred"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        endpoint = probe_url(self.base_url, _ENDPOINT_PATH)
        try:
            async with asyncio.timeout(TOTAL_SEC), httpx.AsyncClient(
                transport=self._transport, timeout=httpx.Timeout(600.0, connect=10.0),
            ) as client:
                for attempt in range(self._max_busy_retries + 1):
                    resp = await client.post(endpoint, data=data, files=files, headers=headers)
                    if resp.status_code != 503 or attempt == self._max_busy_retries:
                        break
                    try:
                        retry_after = min(float(resp.headers.get("Retry-After", "1")), 15.0)
                    except ValueError:
                        retry_after = 1.0
                    await asyncio.sleep(retry_after)
        except TimeoutError:
            raise TranscribeFault(
                "unavailable", f"the recording was not transcribed within {TOTAL_SEC}s",
            ) from None
        except httpx.HTTPError as e:
            raise TranscribeFault(
                "unavailable", f"transcription backend unreachable: {type(e).__name__}",
            ) from None

        if resp.status_code == 503:
            raise TranscribeFault(
                "unavailable", "transcription backend busy, retries exhausted", status=503,
            )
        if resp.status_code >= 400:
            raise _provider_fault(resp)
        try:
            return resp.json()
        except ValueError:
            raise TranscribeFault(
                "provider_rejected", "transcription backend returned a non-JSON body",
                status=resp.status_code,
            )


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
