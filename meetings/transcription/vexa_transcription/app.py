"""The routes, and the steps of one request in order."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Callable, List, Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from vexa_transcription.audio import decode
from vexa_transcription.authorisation import token_check
from vexa_transcription.best_attempt import best_attempt
from vexa_transcription.model import Transcriber
from vexa_transcription.settings import Settings
from vexa_transcription.slots import Slots, read_tier
from vexa_transcription.version import VERSION
from vexa_transcription.voices import Separator, pieces

logger = logging.getLogger(__name__)

TASKS = ("transcribe", "translate")


def create_app(settings: Settings, transcriber: Transcriber, *, slots: Optional[Slots] = None,
               separator: Optional[Callable[[], Separator]] = None, voices_longest_s: float = 1800.0) -> FastAPI:
    """The service on the transcriber given. `lifespan` loads the model; until then `/health` is 503.
    `separator` loads the voice separator on first use; without it `/v1/audio/voices` answers 404. A sound longer
    than `voices_longest_s` is refused (413) before the separator runs.
    The API pages (`/docs`, `/redoc`, `/openapi.json`) are off when `VEXA_ENV` is `production`."""
    slots = slots or Slots(settings.load)
    model = settings.model

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await transcriber.load()
        yield

    app = FastAPI(
        title="Vexa Transcription Service",
        description="OpenAI Whisper API compatible transcription service",
        version=VERSION,
        docs_url="/docs" if settings.public_docs else None,
        redoc_url="/redoc" if settings.public_docs else None,
        openapi_url="/openapi.json" if settings.public_docs else None,
        lifespan=lifespan,
    )

    @app.get("/")
    async def root() -> dict:
        """What runs here. Open: it carries no audio and no text."""
        return {
            "service": "Vexa Transcription Service",
            "worker_id": model.worker_id,
            "model": model.size,
            "device": model.device,
            "status": "ready" if transcriber.loaded else "initializing",
            "endpoints": {"transcribe": "/v1/audio/transcriptions", "health": "/health"},
        }

    @app.get("/health")
    async def health_check():
        """200 once the model is loaded, 503 before. Open: the load balancer asks."""
        body = {
            "status": "healthy" if transcriber.loaded else "unhealthy",
            "worker_id": model.worker_id,
            # UTC, written without an offset.
            "timestamp": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(),
            "model": model.size,
            "device": model.device,
            "gpu_available": model.device == "cuda",
        }
        if model.device == "cuda":
            body["compute_type"] = model.compute_type
        return body if transcriber.loaded else JSONResponse(content=body, status_code=503)

    @app.post("/v1/audio/transcriptions", dependencies=[Depends(token_check(settings.api_token))])
    async def transcribe_audio(
        request: Request,
        file: UploadFile = File(...),
        requested_model: str = Form(..., alias="model"),
        temperature: str = Form("0"),
        language: Optional[str] = Form(None),
        prompt: Optional[str] = Form(None),
        hotwords: Optional[str] = Form(None),
        response_format: str = Form("verbose_json"),
        timestamp_granularities: str = Form("segment"),
        # The OpenAI API's own spelling: a repeated field.
        timestamp_granularities_array: List[str] = Form([], alias="timestamp_granularities[]"),
        max_speech_duration_s: Optional[str] = Form(None),
        min_silence_duration_ms: Optional[str] = Form(None),
        transcription_tier: Optional[str] = Form(None),
        task: str = Form("transcribe"),
    ) -> dict:
        """`{text, language, language_probability, duration, segments}`. The loaded model answers whatever
        `model` names. 400 for audio it cannot read or a field it cannot use, 503 with `Retry-After` when busy,
        504 past the time limit."""
        if not requested_model:
            raise HTTPException(status_code=400, detail="Model parameter is required")
        if task not in TASKS:
            raise HTTPException(status_code=400, detail="task must be transcribe or translate")
        asked_temperature = _number("temperature", temperature)
        max_speech_s = _number("max_speech_duration_s", max_speech_duration_s, endless=True)
        min_silence_ms = _number("min_silence_duration_ms", min_silence_duration_ms, whole=True)
        tier = read_tier(transcription_tier or request.headers.get("X-Transcription-Tier"))
        async with slots.take(tier):
            started = time.time()
            logger.info(f"Received transcription request - tier={tier}, filename: {file.filename}, "
                        f"content_type: {file.content_type}")
            try:
                # ffmpeg may take minutes over a long file; meanwhile the loop serves the other requests.
                audio = await asyncio.to_thread(decode, await file.read())
                answer = await best_attempt(
                    transcriber, audio, settings.decoding, time_limit_s=settings.load.time_limit_s,
                    temperature=asked_temperature or 0.0, language=language, prompt=prompt, hotwords=hotwords,
                    task=task, words="word" in timestamp_granularities or "word" in timestamp_granularities_array,
                    max_speech_s=max_speech_s, min_silence_ms=min_silence_ms)
            except HTTPException:
                raise
            except Exception as e:
                logger.error(f"Transcription failed: {e}", exc_info=True)
                raise HTTPException(status_code=500, detail=str(e))
            logger.info(f"Completed in {time.time() - started:.2f}s - Duration: {answer['duration']:.2f}s, "
                        f"Segments: {len(answer['segments'])}, Language: {answer['language']}")
            return answer

    voices_loaded: list = []
    voices_turn = asyncio.Lock()

    @app.post("/v1/audio/voices", dependencies=[Depends(token_check(settings.api_token))])
    async def tell_voices_apart(file: UploadFile = File(...)) -> dict:
        """`{duration, voices, pieces: [{start, end, voice}]}` for one microphone's sound: when each voice
        speaks, numbered within this sound only. 404 where this service does not tell voices apart, 400 for
        audio it cannot read, 413 for a sound longer than the longest taken. One sound at a time, decoded in its
        turn, so waiting calls hold no decoded sound; the log gets its length and counts, nothing else. It takes a
        deferred slot, so live meetings keep the room reserved for them."""
        if separator is None:
            raise HTTPException(status_code=404, detail="voices_off")
        async with slots.take("deferred"), voices_turn:
            audio = await asyncio.to_thread(decode, await file.read())
            if len(audio) / 16000 > voices_longest_s:
                del audio
                raise HTTPException(status_code=413, detail="too_long")
            started = time.time()
            try:
                if not voices_loaded:
                    voices_loaded.append(await asyncio.to_thread(separator))
                found = await asyncio.to_thread(pieces, voices_loaded[0], audio)
            except Exception as e:
                logger.error(f"Voices failed: {type(e).__name__}")
                raise HTTPException(status_code=500, detail="voices_failed")
            finally:
                duration = len(audio) / 16000
                del audio
        voices = len({p.voice for p in found})
        logger.info(f"Voices in {time.time() - started:.2f}s - Duration: {duration:.2f}s, "
                    f"Voices: {voices}, Pieces: {len(found)}")
        return {"duration": round(duration, 2), "voices": voices, "pieces": [p.as_answer() for p in found]}

    return app


def _number(name: str, value: Optional[str], *, whole: bool = False, endless: bool = False):
    """A form field as a finite number, or positive infinity where `endless` (no cut); None when it is not sent
    or is empty. 400 naming the field when it is not one, before a slot is taken."""
    if value is None or not value.strip():
        return None
    try:
        number = int(value) if whole else float(value)
    except ValueError:
        number = math.nan
    if not (math.isfinite(number) or (endless and number == math.inf)):
        raise HTTPException(status_code=400, detail=f"{name} must be a {'whole number' if whole else 'number'}")
    return number
