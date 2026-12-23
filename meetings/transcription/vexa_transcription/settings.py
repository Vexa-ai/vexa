"""Every setting, read once at the start. Without a token the service does not start."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from vexa_shared.settings_check import ConfigError, SettingsCheck

logger = logging.getLogger(__name__)

preflight = SettingsCheck(Path(__file__).with_name("config.v1.json")).preflight

TRUE_WORDS = ("1", "true", "yes", "y", "on")


@dataclass(frozen=True)
class ModelSettings:
    """Which model runs, and on what."""

    size: str = "large-v3-turbo"        # MODEL_SIZE
    device: str = "cuda"                # DEVICE, without spaces and in lower case
    compute_type: str = "int8"          # COMPUTE_TYPE; int8 halves the memory for about one word in a hundred
    cpu_threads: int = 0                # CPU_THREADS; 0 lets the library choose
    worker_id: str = "1"                # WORKER_ID
    warm_up: bool = False               # WARMUP: one short transcription before the worker reports healthy


@dataclass(frozen=True)
class DecodingSettings:
    """How the model listens, and when its answer is not believed."""

    beam_size: int = 5                              # BEAM_SIZE
    best_of: int = 5                                # BEST_OF
    compression_ratio_threshold: float = 1.8        # COMPRESSION_RATIO_THRESHOLD
    log_prob_threshold: float = -1.0                # LOG_PROB_THRESHOLD
    no_speech_threshold: float = 0.6                # NO_SPEECH_THRESHOLD
    condition_on_previous_text: bool = False        # CONDITION_ON_PREVIOUS_TEXT
    prompt_reset_on_temperature: float = 0.3        # PROMPT_RESET_ON_TEMPERATURE
    repetition_penalty: float = 1.1                 # REPETITION_PENALTY
    no_repeat_ngram_size: int = 3                   # NO_REPEAT_NGRAM_SIZE
    vad_filter: bool = True                         # VAD_FILTER
    vad_threshold: float = 0.5                      # VAD_FILTER_THRESHOLD
    vad_min_silence_ms: int = 160                   # VAD_MIN_SILENCE_DURATION_MS
    vad_max_speech_s: float = 15.0                  # VAD_MAX_SPEECH_DURATION_S; a longer segment is cut
    temperature_fallback: bool = False              # USE_TEMPERATURE_FALLBACK


@dataclass(frozen=True)
class LoadSettings:
    """How much is done at once, and what a caller is told when it is too much."""

    max_active: int                     # MAX_ACTIVE_REQUESTS, else MAX_CONCURRENT_TRANSCRIPTIONS, else default_max_active
    max_waiting: int = 10               # MAX_QUEUE_SIZE
    fail_fast: bool = True              # FAIL_FAST_WHEN_BUSY: refuse at once, so the caller sends a longer piece later
    retry_after_s: int = 1              # BUSY_RETRY_AFTER_S
    realtime_reserved: int = 1          # REALTIME_RESERVED_SLOTS
    #: TRANSCRIPTION_TIMEOUT_S, for one whole request, every temperature tried included. It frees the slot
    #: of a call that never returns and is no limit on slow work: on a 12-core CPU a full 30-second piece
    #: takes about 29 seconds, so a limit near 30 would refuse every one of them. Measure before lowering it,
    #: and raise it where temperature fallback runs on a CPU.
    time_limit_s: float = 120.0


@dataclass(frozen=True)
class Settings:
    api_token: str                      # API_TOKEN
    model: ModelSettings
    decoding: DecodingSettings
    load: LoadSettings
    public_docs: bool = True            # VEXA_ENV is not "production"


def read_settings(env: Optional[Mapping[str, str]] = None) -> Settings:
    """The settings of `env`, the process's own by default. ConfigError when the token is missing or is a
    placeholder from an example file."""
    env = os.environ if env is None else env
    preflight(env)
    device = env.get("DEVICE", "cuda").strip().lower()
    return Settings(
        api_token=env["API_TOKEN"].strip(),
        model=ModelSettings(
            size=env.get("MODEL_SIZE", "large-v3-turbo"),
            device=device,
            compute_type=env.get("COMPUTE_TYPE", "").strip().lower() or "int8",
            cpu_threads=int(env.get("CPU_THREADS", "0")),
            worker_id=env.get("WORKER_ID", "1"),
            warm_up=_boolean(env, "WARMUP", False),
        ),
        decoding=DecodingSettings(
            beam_size=_integer(env, "BEAM_SIZE", 5),
            best_of=_integer(env, "BEST_OF", 5),
            compression_ratio_threshold=_number(env, "COMPRESSION_RATIO_THRESHOLD", 1.8),
            log_prob_threshold=_number(env, "LOG_PROB_THRESHOLD", -1.0),
            no_speech_threshold=_number(env, "NO_SPEECH_THRESHOLD", 0.6),
            condition_on_previous_text=_boolean(env, "CONDITION_ON_PREVIOUS_TEXT", False),
            prompt_reset_on_temperature=_number(env, "PROMPT_RESET_ON_TEMPERATURE", 0.3),
            repetition_penalty=_number(env, "REPETITION_PENALTY", 1.1),
            no_repeat_ngram_size=_integer(env, "NO_REPEAT_NGRAM_SIZE", 3),
            vad_filter=_boolean(env, "VAD_FILTER", True),
            vad_threshold=_number(env, "VAD_FILTER_THRESHOLD", 0.5),
            vad_min_silence_ms=_integer(env, "VAD_MIN_SILENCE_DURATION_MS", 160),
            vad_max_speech_s=_number(env, "VAD_MAX_SPEECH_DURATION_S", 15.0),
            temperature_fallback=_boolean(env, "USE_TEMPERATURE_FALLBACK", False),
        ),
        load=LoadSettings(
            max_active=_integer(env, "MAX_ACTIVE_REQUESTS",
                                _integer(env, "MAX_CONCURRENT_TRANSCRIPTIONS", default_max_active(device))),
            max_waiting=_integer(env, "MAX_QUEUE_SIZE", 10),
            fail_fast=_boolean(env, "FAIL_FAST_WHEN_BUSY", True),
            retry_after_s=_integer(env, "BUSY_RETRY_AFTER_S", 1),
            realtime_reserved=_integer(env, "REALTIME_RESERVED_SLOTS", 1),
            time_limit_s=_number(env, "TRANSCRIPTION_TIMEOUT_S", 120.0),
        ),
        public_docs=env.get("VEXA_ENV", "development") != "production",
    )


def default_max_active(device: str) -> int:
    """20 on exactly `cuda`; 2 on anything else, `auto` included, which may turn out to be a CPU. A CPU
    given 20 jobs finishes none in time, and every request after them is refused."""
    return 20 if device == "cuda" else 2


def _boolean(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    return default if raw is None else raw.strip().lower() in TRUE_WORDS


def _integer(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning(f"Invalid int env {name}={raw!r}, using default {default}")
        return default


def _number(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning(f"Invalid float env {name}={raw!r}, using default {default}")
        return default


__all__ = ["ConfigError", "DecodingSettings", "LoadSettings", "ModelSettings", "Settings", "default_max_active",
           "read_settings"]
