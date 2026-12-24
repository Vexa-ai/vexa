"""GET /ready: a process that cannot serve a request gets none, and is not restarted for it."""
from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app, health
from vexa_meeting_api.health import PipelineWatch
from vexa_meeting_api.machinery.infra.db import database_probe


async def _answers():
    return None


async def _refuses():
    raise ConnectionError("postgresql://user:secret@db")


async def _hangs():
    await asyncio.sleep(60)


@pytest.mark.parametrize("database", [_refuses, _hangs])
def test_without_a_database_it_is_not_ready_and_still_alive(monkeypatch, database):
    monkeypatch.setattr(health, "PROBE_TIMEOUT_S", 0.05)
    client = TestClient(create_app(database_answers=database))
    ready = client.get("/ready")
    assert ready.status_code == 503 and ready.json()["checks"] == {"database": False}
    assert "secret" not in ready.text
    assert client.get("/health").status_code == 200


def test_with_a_database_it_is_ready():
    ready = TestClient(create_app(database_answers=_answers)).get("/ready")
    assert ready.status_code == 200 and ready.json() == {
        "status": "ready", "service": "meeting-api", "checks": {"database": True}}


def test_a_hung_loop_is_not_ready_either():
    watch = PipelineWatch(redis=object(), stream="s", group="g", tick_stale_s=1.0,
                          ticks={"db-writer": time.monotonic() - 10})
    ready = TestClient(create_app(pipeline_watch=watch, database_answers=_answers)).get("/ready")
    assert ready.status_code == 503 and ready.json()["checks"] == {"database": True, "pipeline": False}


async def test_the_question_fails_when_nothing_listens():
    with pytest.raises(Exception):
        await database_probe("postgresql+asyncpg://nobody@127.0.0.1:1/none")()
