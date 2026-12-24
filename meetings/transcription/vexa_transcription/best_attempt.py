"""One request's text: ask the model, and ask again at a higher temperature while the answer looks made up."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Optional

from fastapi import HTTPException

from vexa_transcription.model import Attempt, Transcriber
from vexa_transcription.settings import DecodingSettings

logger = logging.getLogger(__name__)

#: Tried in order when USE_TEMPERATURE_FALLBACK is on; otherwise only the caller's own temperature.
TEMPERATURES = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)


async def best_attempt(transcriber: Transcriber, audio: Any, decoding: DecodingSettings, *,
                       time_limit_s: float, temperature: str, language: Optional[str], prompt: Optional[str],
                       hotwords: Optional[str], task: str, words: bool, max_speech_s: Optional[str],
                       min_silence_ms: Optional[str]) -> dict:
    """The answer's body, from the first attempt that is silence or is believed. When none is, the last one
    is returned as it is, so the caller still has text to judge. `time_limit_s` covers all attempts
    together; past it the answer is 504, the slot is free, and the model stops once the piece it is decoding is done."""
    deadline = time.monotonic() + time_limit_s
    asked = float(temperature) if temperature else 0.0
    options = {
        "language": language,
        "prompt": prompt,
        "hotwords": (hotwords or "").strip() or None,
        "task": task,
        "words": words,
        "max_speech_s": float(max_speech_s) if max_speech_s else decoding.vad_max_speech_s,
        "min_silence_ms": int(min_silence_ms) if min_silence_ms else decoding.vad_min_silence_ms,
    }

    async def first_believed() -> dict:
        for t in TEMPERATURES if decoding.temperature_fallback else (asked,):
            attempt = await transcriber.attempt(audio, decoding, temperature=t, deadline=deadline, **options)
            if is_silence(attempt, decoding):
                logger.info(f"Detected silence (temp={t})")
                return _answer(attempt, [])
            if not looks_made_up(attempt, decoding):
                logger.info(f"Accepted transcription (temp={t})")
                break
            logger.info(f"Rejected transcription as hallucination/low-confidence (temp={t})")
        return _answer(attempt, attempt.segments)

    try:
        return await asyncio.wait_for(first_believed(), timeout=time_limit_s)
    except asyncio.TimeoutError:
        logger.error(f"Transcription exceeded TRANSCRIPTION_TIMEOUT_S={time_limit_s}s for the whole request - "
                     "aborting so the slot is freed")
        raise HTTPException(status_code=504, detail="Transcription timed out")


def is_silence(attempt: Attempt, decoding: DecodingSettings) -> bool:
    """No segment, or every segment is probably not speech and of low confidence."""
    return all(s["no_speech_prob"] > decoding.no_speech_threshold
               and s["avg_logprob"] < decoding.log_prob_threshold for s in attempt.segments)


def looks_made_up(attempt: Attempt, decoding: DecodingSettings) -> bool:
    """Any segment that repeats itself too much or is of too low confidence."""
    return any(s["compression_ratio"] > decoding.compression_ratio_threshold
               or s["avg_logprob"] < decoding.log_prob_threshold for s in attempt.segments)


def _answer(attempt: Attempt, segments: list[dict]) -> dict:
    return {
        "text": " ".join(s["text"].strip() for s in segments).strip(),
        "language": attempt.language,
        "language_probability": attempt.language_probability,
        "duration": segments[-1]["end"] if segments else 0.0,
        "segments": segments,
    }
