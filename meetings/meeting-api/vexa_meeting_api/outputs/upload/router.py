"""``POST /meetings/upload?title=&started_at=&language=&participants=`` — the body is an audio file.

202 with an ``idle`` ``upload`` row; a background job lands the transcript through
``complete_transcript_import`` (``completed``) or ``fail_upload`` (``failed``).
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import shutil
import tempfile
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query, Request

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.machinery.infra import features
from vexa_meeting_api.outputs.transcripts.import_ import normalize_segments, parse_instant_or_epoch, session_uid_for
from vexa_meeting_api.machinery.infra.logs import fault_trace, log_event
from vexa_meeting_api.outputs.upload import audio
from vexa_meeting_api.outputs.upload.audio import UploadFault

PLATFORM = SOURCE = "upload"
FEATURE = "meeting_upload"
SUMMARY = "uploading a recording as a meeting"
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
MAX_DURATION_SEC = 4 * 3600
#: Uploads being received or transcribed at once in this process, one per person; past it, 429.
MAX_IN_FLIGHT = 2
#: How long a client may take to send its file (408 after).
RECEIVE_TIMEOUT_SEC = 900
#: A job may take twice its recording's length plus this; the row is then failed as interrupted.
DEADLINE_GRACE_SEC = 1800
WORKDIR = Path(tempfile.gettempdir()) / "vexa-upload"

MAX_PARTICIPANTS, MAX_NAME_CHARS = 100, 200

log = logging.getLogger(__name__)


def _names(raw: Optional[str]) -> list:
    """The names in ``participants``, each once, in the order given. 422 for anything but a list of names."""
    if raw is None:
        return []
    try:
        names = json.loads(raw)
    except (ValueError, RecursionError):
        names = None
    if (not isinstance(names, list) or len(names) > MAX_PARTICIPANTS
            or not all(isinstance(n, str) and n.strip() and len(n) <= MAX_NAME_CHARS and n.isprintable()
                       for n in names)):
        raise HTTPException(status_code=422, detail=(
            f"'participants' must be a JSON list of up to {MAX_PARTICIPANTS} names, "
            f"each of 1 to {MAX_NAME_CHARS} characters"))
    return list(dict.fromkeys(n.strip() for n in names))


async def _receive(request: Request, path: Path) -> int:
    too_large = HTTPException(status_code=413, detail=f"the upload exceeds {MAX_UPLOAD_BYTES} bytes")
    received = 0
    with open(path, "wb") as out:
        async for chunk in request.stream():
            received += len(chunk)
            if received > MAX_UPLOAD_BYTES:
                raise too_large
            out.write(chunk)
    return received


def build_router(store, backend: Callable[[int], Awaitable[tuple]], publish: Callable[..., Awaitable], *,
                 authority_configured: bool = False, client: Optional[httpx.AsyncClient] = None) -> APIRouter:
    """``backend(user_id)`` → ``(url, token, model, owned)``, the STT backend the caller's bots use;
    ``publish(user_id=, meeting_id=, native_id=, status=, when=)`` tells the caller's open clients."""
    router = APIRouter()
    uploading: set = set()    # the people whose upload this process is receiving or transcribing
    shutil.rmtree(WORKDIR, ignore_errors=True)    # what a previous process left mid-job

    async def transcribe(user_id: int, row: dict, workdir: Path, started: Optional[datetime],
                         accepted: datetime, deadline: datetime, language: Optional[str], stt: tuple) -> None:
        meeting_id = int(row["id"])
        try:
            async with asyncio.timeout((deadline - datetime.now(timezone.utc)).total_seconds()):
                pcm = workdir / "audio.pcm"
                duration = await asyncio.to_thread(audio.decode, workdir / "source", pcm, MAX_DURATION_SEC)
                if duration > MAX_DURATION_SEC:
                    raise UploadFault("upload", "too_long")
                async with httpx.AsyncClient() if client is None else nullcontext(client) as http:
                    raw = await audio.transcribe(pcm, audio.asker(http, *stt, language))
            session_uid = session_uid_for(SOURCE, meeting_id)
            segments, reason = normalize_segments(raw, session_uid)
            if reason:
                raise UploadFault("transcript", "empty" if not raw else "invalid")
            start = started or accepted - timedelta(seconds=duration)
            result = await store.complete_transcript_import(
                user_id, meeting_id, segments=segments, started_at=start,
                ended_at=start + timedelta(seconds=duration), source=SOURCE, session_uid=session_uid)
            if not result or result.get("error"):
                raise UploadFault("store", "refused")
            status, when = "completed", result.get("end_time")
            log_event("meeting_upload_transcribed", audience="user", span="meetings.upload", user_id=user_id,
                      meeting_id=str(meeting_id), fields={"segments": len(segments), "duration_sec": round(duration)})
        except Exception as e:  # noqa: BLE001 — every failure ends the row `failed`, typed
            fault = e if isinstance(e, UploadFault) else UploadFault(
                "upload", "timeout" if isinstance(e, TimeoutError) else "internal")
            if fault.kind == "internal":
                log.error("upload job for meeting %s failed: %s", meeting_id, fault_trace(e))
            log_event("meeting_upload_failed", audience="user", level="warning", span="meetings.upload",
                      user_id=user_id, meeting_id=str(meeting_id), fields={**fault.as_dict(), "error": type(e).__name__})
            failed = await store.fail_upload(meeting_id, fault.as_dict())
            status, when = ("failed", failed["end_time"]) if failed else (None, None)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            uploading.discard(user_id)
        if status:
            await publish(user_id=user_id, meeting_id=meeting_id, native_id=row["native_meeting_id"],
                          status=status, when=when)

    @router.post("/meetings/upload", status_code=202)
    async def upload_recording(
        request: Request,
        background: BackgroundTasks,
        title: Optional[str] = Query(default=None, max_length=512),
        started_at: Optional[str] = Query(
            default=None, description="ISO-8601 or epoch seconds; default: the upload time minus its length."),
        language: Optional[str] = Query(default=None, max_length=16),
        participants: Optional[str] = Query(
            default=None, description='Who was there: a JSON list of names, such as ["Ana", "Bo"].'),
        x_user_id: Optional[str] = Header(default=None),
    ):
        user_id = resolve_user_id(x_user_id)
        if not features.switched_on(FEATURE):
            raise HTTPException(status_code=403, detail=features.refusal(FEATURE, SUMMARY))
        if authority_configured:
            raise HTTPException(status_code=403, detail="this deployment's service authority admits bots only")
        names = _names(participants)
        started = parse_instant_or_epoch(started_at)
        if started_at and started is None:
            raise HTTPException(status_code=422, detail="'started_at' is neither ISO-8601 nor epoch seconds")
        if started and started > datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="'started_at' is in the future")
        url, token, model, owned = await backend(user_id)
        if not url:
            raise HTTPException(status_code=503, detail="no transcription backend is configured")
        if not owned:
            raise HTTPException(status_code=409, detail="uploads are transcribed only by this deployment's "
                                                        "backend, and your bots use your own")
        if user_id in uploading or len(uploading) >= MAX_IN_FLIGHT:
            raise HTTPException(status_code=429, headers={"Retry-After": "60"}, detail=(
                "your previous upload is still being transcribed" if user_id in uploading
                else f"this server is taking {MAX_IN_FLIGHT} uploads already"))
        uploading.add(user_id)
        workdir = None
        try:
            WORKDIR.mkdir(parents=True, exist_ok=True)
            workdir = Path(tempfile.mkdtemp(dir=WORKDIR))
            try:
                async with asyncio.timeout(RECEIVE_TIMEOUT_SEC):
                    received = await _receive(request, workdir / "source")
            except TimeoutError:
                raise HTTPException(status_code=408, detail=f"the upload took longer than {RECEIVE_TIMEOUT_SEC}s")
            try:
                duration = await asyncio.to_thread(audio.probe, workdir / "source")
            except UploadFault as fault:
                raise HTTPException(status_code=503, detail=str(fault))
            if duration is None:
                raise HTTPException(status_code=415, detail="the upload is not an audio file ffmpeg can read")
            if duration > MAX_DURATION_SEC:
                raise HTTPException(status_code=413,
                                    detail=f"the recording is {duration:.0f}s long (max {MAX_DURATION_SEC}s)")
            accepted = datetime.now(timezone.utc)
            deadline = accepted + timedelta(seconds=2 * (duration or MAX_DURATION_SEC) + DEADLINE_GRACE_SEC)
            row = await store.create_planned_meeting(
                user_id, platform=PLATFORM, native_meeting_id=f"up-{secrets.token_hex(6)}",
                title=(title or "").strip() or None, auto_join=False, upload={"deadline": deadline.isoformat()},
                participants=names)
            log_event("meeting_upload_accepted", audience="user", span="meetings.upload", user_id=user_id,
                      meeting_id=str(row["id"]), fields={"bytes": received})
        except BaseException:
            if workdir:
                shutil.rmtree(workdir, ignore_errors=True)
            uploading.discard(user_id)
            raise
        background.add_task(transcribe, user_id, row, workdir, started, accepted, deadline, language,
                            (url, token, model))
        return row

    return router
