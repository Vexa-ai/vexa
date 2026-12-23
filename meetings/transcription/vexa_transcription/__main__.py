"""`python -m vexa_transcription`: read the settings, load the model, serve on `PORT` (default 8000)."""
from __future__ import annotations

import logging
import os
from typing import Mapping, Optional

from fastapi import FastAPI

from vexa_transcription.app import create_app
from vexa_transcription.model import WhisperTranscriber
from vexa_transcription.settings import check, read_settings

logger = logging.getLogger(__name__)


def production_app(env: Optional[Mapping[str, str]] = None) -> FastAPI:
    """The app on the real model, which loads when the app starts."""
    settings = read_settings(env)
    logger.info(f"Quality params - {settings.decoding}")
    return create_app(settings, WhisperTranscriber(settings.model, slots=settings.load.max_active))


def log_format(worker_id: str) -> str:
    """Each line names the worker, so the logs of several behind one load balancer can be told apart."""
    worker = worker_id.replace("%", "%%")
    return f"%(asctime)s - %(name)s - %(levelname)s - Worker {worker} - %(message)s"


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format=log_format(check.text("WORKER_ID", "1")))
    uvicorn.run(production_app(), host="0.0.0.0", port=check.integer("PORT", 8000),
                log_level=os.getenv("LOG_LEVEL", "info"))


if __name__ == "__main__":
    main()
