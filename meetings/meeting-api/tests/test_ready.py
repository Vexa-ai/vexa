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
            def first(self):
                return answer
        return _Result()


@pytest.mark.parametrize("answer", [(False, None), None])
async def test_it_is_not_ready_before_the_schema_step_made_the_hold_functions(monkeypatch, answer):
    import sqlalchemy.ext.asyncio as engines

    from vexa_shared.meeting_tables.legal_hold import HOLD_TABLES_READABLE

    connection = _Connection(answer)
    monkeypatch.setattr(engines, "create_async_engine",
                        lambda *a, **k: type("E", (), {"connect": lambda self: connection})())
    ask = database_probe("postgresql+asyncpg://db/vexa", serves_when=HOLD_TABLES_READABLE)
    with pytest.raises(LookupError):
        await ask()
    assert connection.asked == [HOLD_TABLES_READABLE]
    connection.answer = (True, None)
    await ask()


def test_not_ready_says_why_and_asks_once_in_its_time(monkeypatch):
    from vexa_meeting_api.machinery.infra.db import NotReady

    asked = []

    async def lacks_a_right():
        asked.append(1)
        raise NotReady("the login m cannot read legal_holds; the owner of the tables gives: GRANT ...")

    client = TestClient(create_app(database_answers=lacks_a_right))
    answers = [client.get("/ready") for _ in range(20)]
    assert {a.status_code for a in answers} == {503}
    assert answers[0].json()["reason"].startswith("the login m cannot read legal_holds")
    assert len(asked) == 1
    monkeypatch.setattr(health, "DATABASE_ANSWER_KEPT_S", 0.0)
    client.get("/ready")
    assert len(asked) == 2


def test_a_driver_error_is_never_the_reason():
    ready = TestClient(create_app(database_answers=_refuses)).get("/ready")
    assert ready.json()["reason"] == "the database did not answer" and "secret" not in ready.text


def test_the_service_asks_for_the_hold_functions_before_it_serves():
    import inspect

    from vexa_meeting_api.boot import wiring

    assert "serves_when=HOLD_TABLES_READABLE" in inspect.getsource(wiring)


def test_a_right_lost_after_serving_keeps_the_process_in_service_and_says_so(monkeypatch):
    from vexa_meeting_api.machinery.infra.db import NotReady

    monkeypatch.setattr(health, "DATABASE_ANSWER_KEPT_S", 0.0)
    state = {"lacks": None}

    async def database():
        if state["lacks"]:
            raise NotReady(state["lacks"])

    client = TestClient(create_app(database_answers=database))
    assert client.get("/ready").status_code == 200
    state["lacks"] = "the login m cannot read legal_holds; the owner of the tables gives: GRANT ..."
    assert client.get("/ready").status_code == 200
    assert "cannot read legal_holds" in client.get("/health").json()["database"]
    state["lacks"] = None
    assert client.get("/ready").status_code == 200 and "database" not in client.get("/health").json()


def test_a_process_that_never_could_stays_not_ready():
    from vexa_meeting_api.machinery.infra.db import NotReady

    async def database():
        raise NotReady("the login m cannot read legal_holds")

    client = TestClient(create_app(database_answers=database))
    assert client.get("/ready").status_code == 503 and "database" not in client.get("/health").json()
