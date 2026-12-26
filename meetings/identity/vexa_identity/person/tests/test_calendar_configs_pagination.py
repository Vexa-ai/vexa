"""Internal calendar discovery pagination, without a database or Docker."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from vexa_identity.people import pending_deletion
from vexa_identity.person.calendars import decode_configs_cursor, encode_configs_cursor
from vexa_identity.db import get_db
from vexa_identity.app import create_app


@pytest.mark.parametrize("value", [1, 200, 2147483647])
def test_cursor_roundtrip(value):
    assert decode_configs_cursor(encode_configs_cursor(value)) == value


@pytest.mark.parametrize("cursor", ["", "!", "djE6MA", "djE6LTE", "djI6MQ", "djE6MDE", "djE6MjE0NzQ4MzY0OA"])
def test_invalid_cursor(cursor):
    with pytest.raises(HTTPException) as exc:
        decode_configs_cursor(cursor)
    assert exc.value.status_code == 422


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", "test-secret")
    app = create_app()
    queries = []

    class DB:
        async def execute(self, query):
            queries.append(query)
            after = query.compile().params.get("id_1", 0)
            limit = query._limit_clause
            rows = [SimpleNamespace(id=i, data={"calendar_ics_url": f"https://calendar.test/{i}"})
                    for i in range(1, 4) if i > after][:None if limit is None else limit.value]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    async def db():
        yield DB()

    app.dependency_overrides[get_db] = db
    with TestClient(app) as c:
        yield c, queries


def test_pages_and_internal_gate(client):
    c, queries = client
    assert c.get("/internal/calendar-configs").status_code == 403
    headers = {"X-Internal-Secret": "test-secret"}
    first = c.get("/internal/calendar-configs?limit=2", headers=headers).json()
    assert [v["user_id"] for v in first["configs"]] == [1, 2]
    second = c.get("/internal/calendar-configs", params={"limit": 2, "cursor": first["next_cursor"]}, headers=headers).json()
    assert [v["user_id"] for v in second["configs"]] == [3]
    assert second["next_cursor"] is None
    assert "ORDER BY users.id" in str(queries[0])
    default = c.get("/internal/calendar-configs", headers=headers)
    assert [v["user_id"] for v in default.json()["configs"]] == [1, 2, 3]  # no limit: everybody
    assert default.json()["next_cursor"] is None


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 501}, {"limit": "bad"}, {"cursor": "bad"}])
def test_parameter_validation(client, params):
    c, queries = client
    response = c.get("/internal/calendar-configs", params=params, headers={"X-Internal-Secret": "test-secret"})
    assert response.status_code == 422
    assert queries == []


def test_one_person_is_asked_for_by_id(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", "test-secret")
    app, queries = create_app(), []

    class DB:
        async def execute(self, query):
            queries.append(query)
            rows = [SimpleNamespace(id=7, data={"calendar_ics_url": "https://calendar.test/7"})]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    async def db():
        yield DB()

    app.dependency_overrides[get_db] = db
    with TestClient(app) as c:
        headers = {"X-Internal-Secret": "test-secret"}
        answer = c.get("/internal/calendar-configs", params={"user_id": 7}, headers=headers).json()
        assert c.get("/internal/calendar-configs", params={"user_id": 0}, headers=headers).status_code == 422
    assert [v["user_id"] for v in answer["configs"]] == [7] and answer["next_cursor"] is None
    (query,) = queries
    sql = str(query)
    assert "users.id = :id_1" in sql and query.compile().params["id_1"] == 7
    assert pending_deletion.KEY in query.compile().params.values()   # a person being deleted is still left out
