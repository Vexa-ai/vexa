"""Every setting, read once at the start. A missing token, or a value of the wrong kind, stops the start
and is named; nothing is replaced by a default because of a typo."""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from vexa_shared.settings_check import ConfigError, SettingsCheck

check = SettingsCheck(Path(__file__).with_name("config.v1.json"))

BOOLEANS = {**dict.fromkeys(("1", "true", "yes", "y", "on"), True),
            **dict.fromkeys(("0", "false", "no", "n", "off"), False)}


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
    """The settings of `env`, the process's own by default. ConfigError names every value that cannot be
    read, or the token when it is missing or is a placeholder from an example file."""
    env = os.environ if env is None else env
    read = _Reader(env)
    check.preflight(env)
    device = read.text("DEVICE", "cuda").lower()
    settings = Settings(
        api_token=env["API_TOKEN"].strip(),
        model=ModelSettings(
            size=read.text("MODEL_SIZE", "large-v3-turbo"),
            device=device,
            compute_type=read.text("COMPUTE_TYPE", "int8").lower(),
            cpu_threads=read.integer("CPU_THREADS", 0),
            worker_id=read.text("WORKER_ID", "1"),
            warm_up=read.boolean("WARMUP", False),
        ),
        decoding=DecodingSettings(
            beam_size=read.integer("BEAM_SIZE", 5),
            best_of=read.integer("BEST_OF", 5),
            compression_ratio_threshold=read.number("COMPRESSION_RATIO_THRESHOLD", 1.8),
            log_prob_threshold=read.number("LOG_PROB_THRESHOLD", -1.0),
            no_speech_threshold=read.number("NO_SPEECH_THRESHOLD", 0.6),
            condition_on_previous_text=read.boolean("CONDITION_ON_PREVIOUS_TEXT", False),
            prompt_reset_on_temperature=read.number("PROMPT_RESET_ON_TEMPERATURE", 0.3),
            repetition_penalty=read.number("REPETITION_PENALTY", 1.1),
            no_repeat_ngram_size=read.integer("NO_REPEAT_NGRAM_SIZE", 3),
            vad_filter=read.boolean("VAD_FILTER", True),
            vad_threshold=read.number("VAD_FILTER_THRESHOLD", 0.5),
            vad_min_silence_ms=read.integer("VAD_MIN_SILENCE_DURATION_MS", 160),
            vad_max_speech_s=read.number("VAD_MAX_SPEECH_DURATION_S", 15.0),
            temperature_fallback=read.boolean("USE_TEMPERATURE_FALLBACK", False),
        ),
        load=LoadSettings(
            max_active=read.integer("MAX_ACTIVE_REQUESTS", read.integer("MAX_CONCURRENT_TRANSCRIPTIONS",
                                                                        default_max_active(device))),
            max_waiting=read.integer("MAX_QUEUE_SIZE", 10),
            fail_fast=read.boolean("FAIL_FAST_WHEN_BUSY", True),
            retry_after_s=read.integer("BUSY_RETRY_AFTER_S", 1),
            realtime_reserved=read.integer("REALTIME_RESERVED_SLOTS", 1),
            time_limit_s=read.number("TRANSCRIPTION_TIMEOUT_S", 120.0),
        ),
        public_docs=read.text("VEXA_ENV", "development") != "production",
    )
    if read.faults:
        raise ConfigError(f"transcription is misconfigured and refuses to boot — {'; '.join(read.faults)}")
    return settings


def default_max_active(device: str) -> int:
    """20 on exactly `cuda`; 2 on anything else, `auto` included, which may turn out to be a CPU. A CPU
    given 20 jobs finishes none in time, and every request after them is refused."""
    return 20 if device == "cuda" else 2


class _Reader:
    """Values by kind. An empty one means the default; one that cannot be read is noted in `faults`."""

    def __init__(self, env: Mapping[str, str]) -> None:
        self._env = env
        self.faults: list[str] = []

    def text(self, name: str, default: str) -> str:
        return (self._env.get(name) or "").strip() or default

    def integer(self, name: str, default: int) -> int:
        return self._read(name, default, int, "a whole number")

    def number(self, name: str, default: float) -> float:
        return self._read(name, default, _finite, "a number")

    def boolean(self, name: str, default: bool) -> bool:
        return self._read(name, default, lambda raw: BOOLEANS[raw.lower()], "true or false")

    def _read(self, name, default, kind, must_be):
        raw = self.text(name, "")
        if not raw:
            return default
        try:
            return kind(raw)
        except (ValueError, KeyError):
            self.faults.append(f"{name} must be {must_be}, not {raw!r}")
            return default


def _finite(raw: str) -> float:
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError(raw)
    return value


__all__ = ["ConfigError", "DecodingSettings", "LoadSettings", "ModelSettings", "Settings", "default_max_active",
           "read_settings"]
