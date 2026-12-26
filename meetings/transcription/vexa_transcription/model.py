"""The model behind one port: samples in, segments out."""
from __future__ import annotations

import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Protocol

import numpy as np
from faster_whisper import WhisperModel  # runs on CTranslate2, so PyTorch is not needed

from vexa_transcription.settings import DecodingSettings, ModelSettings

logger = logging.getLogger(__name__)

MODEL_FOLDER = "/app/models"

WARM_UP_SECONDS = 1.0
WARM_UP_RATE = 16000
WARM_UP_TONE_HZ = 220.0
WARM_UP_LOUDNESS = 0.1


@dataclass(frozen=True)
class Attempt:
    """What the model said at one temperature. Each segment is a dict in the shape the answer carries."""

    language: str
    language_probability: float
    segments: list[dict] = field(default_factory=list)


class Transcriber(Protocol):
    """What the routes need of a model."""

    @property
    def loaded(self) -> bool: ...

    async def load(self) -> None: ...

    async def attempt(self, audio: Any, decoding: DecodingSettings, *, temperature: float,
                      language: Optional[str], prompt: Optional[str], hotwords: Optional[str], task: str,
                      words: bool, max_speech_s: float, min_silence_ms: int, deadline: float) -> Attempt:
        """`deadline` is a `time.monotonic()` value; past it the call raises TimeoutError."""


class WhisperTranscriber:
    """faster-whisper, each call on a worker thread. A call past its deadline gives its thread back once the
    piece of audio the model is decoding is done (up to about 30 s of sound; on a CPU, about as long to decode).
    Until then it holds its thread. There is one thread more than there are slots, so the next request finds
    one while a single late call finishes; several late calls at once can still make it wait."""

    def __init__(self, settings: ModelSettings, *, slots: int) -> None:
        self._settings = settings
        self._model: Optional[Any] = None
        self._threads = ThreadPoolExecutor(max_workers=slots + 1)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    async def load(self) -> None:
        """Fetch the model into MODEL_FOLDER if it is not there, and load it. A failure stops the start.
        Warns when a medium or large model is asked of a CPU: it does not keep up with a live meeting."""
        s = self._settings
        logger.info(f"Starting up - Device: {s.device}, Model: {s.size}, "
                    f"Compute: {s.compute_type}")
        if s.device == "cpu" and too_slow_for_cpu(s.size):
            logger.warning(
                f"Running {s.size} on CPU - the medium/large model family "
                "is known not to keep pace with real-time meeting audio on CPU regardless of "
                "concurrency tuning (medium sheds load with 503 'Service busy'; large-v3-turbo "
                "measured ~0.95x realtime - a ~30s chunk takes ~29s to transcribe), and the "
                "client's 30s abort will fire on full-size chunks. Use a smaller MODEL_SIZE "
                "(e.g. small) or a GPU device for realtime workloads."
            )
        options = {"cpu_threads": s.cpu_threads} if s.device == "cpu" and s.cpu_threads > 0 else {}
        try:
            model = WhisperModel(model_size_or_path=s.size, device=s.device, compute_type=s.compute_type,
                                 download_root=MODEL_FOLDER, **options)
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            raise
        if s.warm_up:
            warm_up(model)
        # Kept only now, so the worker is not healthy before its warm-up is over.
        self._model = model
        logger.info(f"Ready - Model loaded successfully")

    async def attempt(self, audio, decoding, *, temperature, language, prompt, hotwords, task, words,
                      max_speech_s, min_silence_ms, deadline) -> Attempt:
        def run() -> Attempt:
            _check(deadline)
            # The library decodes while its segments are read, so they are read here, on the worker thread.
            segments, info = self._model.transcribe(
                audio,
                language=language,
                task=task,
                initial_prompt=prompt,
                hotwords=hotwords,
                temperature=temperature,
                beam_size=decoding.beam_size,
                best_of=decoding.best_of,
                compression_ratio_threshold=decoding.compression_ratio_threshold,
                log_prob_threshold=decoding.log_prob_threshold,
                no_speech_threshold=decoding.no_speech_threshold,
                condition_on_previous_text=decoding.condition_on_previous_text,
                prompt_reset_on_temperature=decoding.prompt_reset_on_temperature,
                repetition_penalty=decoding.repetition_penalty,
                no_repeat_ngram_size=decoding.no_repeat_ngram_size,
                vad_filter=decoding.vad_filter,
                vad_parameters={
                    "threshold": decoding.vad_threshold,
                    "min_silence_duration_ms": min_silence_ms,
                    "max_speech_duration_s": max_speech_s,
                },
                word_timestamps=words,
            )
            return Attempt(info.language, getattr(info, "language_probability", 0.0),
                           _as_dicts(segments, temperature, words, deadline))

        return await asyncio.get_running_loop().run_in_executor(self._threads, run)


def warm_up(model: Any) -> None:
    """One short tone through the model. The first call of a fresh model pays for memory and set-up, which
    would otherwise land on the first caller. A failure is logged and does not stop the start."""
    at = np.arange(int(WARM_UP_SECONDS * WARM_UP_RATE), dtype=np.float32) / WARM_UP_RATE
    tone = (WARM_UP_LOUDNESS * np.sin(2 * np.pi * WARM_UP_TONE_HZ * at)).astype(np.float32)
    started = time.time()
    try:
        segments, _ = model.transcribe(tone, beam_size=1, language="en", vad_filter=False)
        for _ in segments:
            pass
        logger.info(f"Warm-up inference took {time.time() - started:.2f}s")
    except Exception as e:
        logger.warning(f"Warm-up inference failed (continuing): {e}")


def too_slow_for_cpu(size: str) -> bool:
    """The medium and large families. A distilled model is not one of them, whatever its name contains."""
    return size.strip().lower().startswith(("medium", "large"))


def _check(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise TimeoutError("past the request's time limit")


def _as_dicts(segments: Iterable[Any], temperature: float, words: bool, deadline: float) -> list[dict]:
    """Reading a segment makes the model decode the piece that holds it, so the deadline is checked after each
    segment, before the next is read."""
    dicts = []
    for number, s in enumerate(segments):
        _check(deadline)
        one = {
            "id": number,
            "seek": 0,
            "start": s.start,
            "end": s.end,
            "text": s.text,
            "tokens": [],
            "temperature": temperature,
            "avg_logprob": s.avg_logprob,
            "compression_ratio": s.compression_ratio,
            "no_speech_prob": s.no_speech_prob,
            "audio_start": s.start,
            "audio_end": s.end,
        }
        if words and getattr(s, "words", None):
            one["words"] = [{"word": w.word, "start": w.start, "end": w.end, "probability": w.probability}
                            for w in s.words]
        dicts.append(one)
    return dicts
