"""Wires the transcript service alone, and keeps the names other parts import from here."""
from __future__ import annotations

import os
from typing import Optional

from vexa_meeting_api.outputs.transcripts.redis_bus import RedisStreamBus
from vexa_meeting_api.outputs.transcripts.sql import SqlAlchemyTranscriptStore

__all__ = ["RedisStreamBus", "SqlAlchemyTranscriptStore", "build_production_app"]


def build_production_app(
    *,
    database_url: Optional[str] = None,
    redis_url: Optional[str] = None,
):
    """Construct the collector app with real SQLAlchemy-async + redis adapters from env.

    Lazy-imports SQLAlchemy + redis so the package can be imported (and unit-tested with fakes)
    without those runtime deps installed in the gate venv.
    """
    import redis.asyncio as aioredis
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from vexa_meeting_api.machinery.infra.db import build_engine
    from vexa_meeting_api.outputs.transcripts.app import create_app

    database_url = database_url or os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@postgres:5432/vexa"
    )
    redis_url = redis_url or os.getenv("REDIS_URL", "redis://redis:6379/0")

    engine = build_engine(database_url)  # #635: env-steered pool
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    # #528: hardened Redis client (see meeting_api/__main__.py) — bounded timeouts + keepalive +
    # health checks so a Redis blip self-heals within socket_timeout instead of hanging the consumer.
    redis_client = aioredis.from_url(
        redis_url, decode_responses=True,
        socket_timeout=10, socket_connect_timeout=5, socket_keepalive=True,
        health_check_interval=30, retry_on_timeout=True,
    )

    store = SqlAlchemyTranscriptStore(session_factory, redis_client=redis_client)
    bus = RedisStreamBus(redis_client)
    return create_app(store, bus)
