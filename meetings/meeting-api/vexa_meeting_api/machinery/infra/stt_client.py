"""The speech backend's client for recorded audio: one file in, its parsed ``verbose_json`` answer out.

It speaks the OpenAI-compatible ``POST /v1/audio/transcriptions``. ``transcribe/`` sends the recording of a
meeting with it and ``upload/`` the windows of an uploaded file; each maps ``SttError`` to its own fault.
How long to wait for a busy backend is each route's own decision, its ``Patience``.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

import httpx

from vexa_meeting_api.machinery.infra.config_preflight import probe_url
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.doors.outbound.text_mask import MASK, mask

PATH = "/v1/audio/transcriptions"
#: Without a usable ``Retry-After``: 1 s, 2 s, 4 s, up to this.
_LONGEST_BACKOFF_SEC = 30.0
#: An error code as OpenAI-compatible backends write it (``model_not_found``). Anything else in that field
#: is not passed on: without digits and dashes, no key and no address fits.
_ERROR_CODE = re.compile(r"[a-z_]{1,64}")
#: Characters of a backend's answer that go to the log.
_LOGGED_ANSWER = 500


@dataclass(frozen=True)
class Backend:
    url: str
    token: Optional[str] = None
    model: Optional[str] = None


@dataclass(frozen=True)
class Patience:
    """How long one file may take, and what is worth asking again."""

    request_sec: float                 # one request
    budget_sec: float                  # the requests and the pauses between them, together
    asks_again: Callable[[int], bool]  # the statuses that mean "later"
    reconnects: bool                   # whether a lost connection is tried again
    longest_pause_sec: float           # the most of a ``Retry-After`` that is honoured
    attempts: Optional[int] = None     # None: as many as the budget holds


class SttError(Exception):
    """No answer to use. ``kind``: ``refused`` (with ``status``, and the ``code`` the backend named),
    ``unavailable`` (busy or unreachable for as long as the route waits; ``lost`` names the connection's
    error) or ``bad_answer`` (not a JSON object)."""

    def __init__(self, kind: str, *, status: Optional[int] = None, code: Optional[str] = None,
                 lost: Optional[str] = None):
        super().__init__(kind)
        self.kind, self.status, self.code, self.lost = kind, status, code, lost


def _refused(resp: httpx.Response, token: Optional[str]) -> SttError:
    """The answer is the backend's own text and may quote a credential or an address of this deployment.
    It is not given on; the log has it, masked and cut short."""
    code: Optional[str] = None
    try:
        code = resp.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):    # not the OpenAI error envelope
        pass
    if not isinstance(code, str) or not _ERROR_CODE.fullmatch(code):
        code = None
    fields = {"status": resp.status_code, "code": code}
    if resp.status_code not in (401, 403):       # these quote the credential, often half hidden already
        answer = resp.text[:4 * _LOGGED_ANSWER]
        if token:
            answer = answer.replace(token, MASK)
        fields["answer"] = mask(answer)[:_LOGGED_ANSWER]
    log_event("stt_refused", audience="system", level="warning", span="stt", fields=fields)
    return SttError("refused", status=resp.status_code, code=code)


def _pause(retry_after: Optional[str], attempt: int, longest: float) -> float:
    if retry_after and re.fullmatch(r"\d{1,9}(\.\d+)?", retry_after):
        return min(max(float(retry_after), 1.0), longest)
    return min(2.0 ** min(attempt, 10), _LONGEST_BACKOFF_SEC, longest)


async def send(client: httpx.AsyncClient, backend: Backend, audio: bytes, *, filename: str,
               content_type: str, language: Optional[str], patience: Patience,
               sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> dict:
    """The backend's answer to one audio file, or ``SttError``.

    The ``deferred`` tier keeps live meetings first on a shared backend. It travels as a header: a strict
    backend refuses a form field it does not know, and ignores a header."""
    headers = {"X-Transcription-Tier": "deferred"}
    if backend.token:
        headers["Authorization"] = f"Bearer {backend.token}"
    form = {"model": backend.model or "whisper-1", "response_format": "verbose_json"}
    if language:
        form["language"] = language
    endpoint = probe_url(backend.url, PATH)
    waited, attempt = 0.0, 0
    while True:
        sent = time.monotonic()
        status = retry_after = lost = None
        try:
            resp = await client.post(
                endpoint, headers=headers, data=form, files={"file": (filename, audio, content_type)},
                timeout=httpx.Timeout(patience.request_sec, connect=10.0))
        except httpx.HTTPError as e:
            lost = type(e).__name__
            if not (patience.reconnects and isinstance(e, httpx.TransportError)):
                raise SttError("unavailable", lost=lost) from None
        else:
            status = resp.status_code
            if status < 300:
                try:
                    answer = resp.json()
                except ValueError:
                    answer = None
                if not isinstance(answer, dict):
                    raise SttError("bad_answer", status=status)
                return answer
            if not patience.asks_again(status):
                raise _refused(resp, backend.token)
            retry_after = resp.headers.get("Retry-After")
        waited += time.monotonic() - sent
        pause = _pause(retry_after, attempt, patience.longest_pause_sec)
        attempt += 1
        if attempt == patience.attempts or waited + pause > patience.budget_sec:
            raise SttError("unavailable", status=status, lost=lost)
        await sleep(pause)
        waited += pause
