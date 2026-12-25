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


class _Connection:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        self.asked.append(str(statement))
        answer = self.answer

        class _Result:
            def scalar(self):
                return answer
        return _Result()


@pytest.mark.parametrize("answer", [False, None])
async def test_it_is_not_ready_before_the_schema_step_made_the_hold_functions(monkeypatch, answer):
    import sqlalchemy.ext.asyncio as engines

    from vexa_shared.meeting_tables.legal_hold import HOLD_FUNCTIONS_MADE

    connection = _Connection(answer)
    monkeypatch.setattr(engines, "create_async_engine",
                        lambda *a, **k: type("E", (), {"connect": lambda self: connection})())
    ask = database_probe("postgresql+asyncpg://db/vexa", serves_when=HOLD_FUNCTIONS_MADE)
    with pytest.raises(LookupError):
        await ask()
    assert connection.asked == [HOLD_FUNCTIONS_MADE]
    connection.answer = True
    await ask()


def test_the_service_asks_for_the_hold_functions_before_it_serves():
    import inspect

    from vexa_meeting_api.boot import wiring

    assert "serves_when=HOLD_FUNCTIONS_MADE" in inspect.getsource(wiring)
