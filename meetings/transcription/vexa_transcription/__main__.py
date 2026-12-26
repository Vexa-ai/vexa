"""`python -m vexa_transcription`: read the settings, load the model, serve on `PORT` (default 8000)."""
from __future__ import annotations

import logging
from typing import Mapping, Optional

from fastapi import FastAPI

from vexa_transcription.app import create_app
from vexa_transcription.model import WhisperTranscriber
from vexa_transcription.settings import ConfigError, check, read_settings
from vexa_transcription.voices import read_voices_settings, separator_from

logger = logging.getLogger(__name__)

#: LOG_LEVEL's words, as uvicorn takes them, for the service's own loggers. Python has no trace level.
LEVELS = {"critical": logging.CRITICAL, "error": logging.ERROR, "warning": logging.WARNING, "info": logging.INFO,
          "debug": logging.DEBUG, "trace": logging.DEBUG}


def production_app(env: Optional[Mapping[str, str]] = None) -> FastAPI:
    """The app on the real model, which loads when the app starts."""
    settings = read_settings(env)
    logger.info(f"Quality params - {settings.decoding}")
    voices = read_voices_settings(env)
    return create_app(settings, WhisperTranscriber(settings.model, slots=settings.load.max_active),
                      separator=separator_from(voices), voices_longest_s=voices.longest_s)


def log_format(worker_id: str) -> str:
    """Each line names the worker, so the logs of several behind one load balancer can be told apart."""
    worker = worker_id.replace("%", "%%")
    return f"%(asctime)s - %(name)s - %(levelname)s - Worker {worker} - %(message)s"


def main() -> None:
    import uvicorn

    level = check.text("LOG_LEVEL", "info").strip().lower()
    if level not in LEVELS:
        raise ConfigError(f"transcription is misconfigured and refuses to boot — LOG_LEVEL must be one of "
                          f"{', '.join(LEVELS)}")
    logging.basicConfig(level=LEVELS[level], format=log_format(check.text("WORKER_ID", "1")))
    uvicorn.run(production_app(), host="0.0.0.0", port=check.integer("PORT", 8000), log_level=level)


if __name__ == "__main__":
    main()
