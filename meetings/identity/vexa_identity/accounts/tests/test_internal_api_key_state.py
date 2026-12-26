"""GET /internal/users/{id}/api-keys/{key_id}: is one of a person's API keys still live?

A service that acts on a request later (meeting-api's admission queue) names the key by the id
/internal/validate answered as `key_id`, never the key. The door answers `{"active": bool}` only:
live when a row with that id belongs to that person and has not expired. It reads, and stamps no
last-used time. No database: `get_db` is overridden with a session that knows a few key rows.
"""
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_identity.db import get_db
from vexa_identity.app import create_app

INTERNAL = "internal-secret-for-tests"


class _Session:
    def __init__(self, rows):
        self._rows = rows              # {(key_id, user_id): expires_at}
        self.account = {}              # the data of the account the key belongs to
        self.commits = 0

    async def execute(self, stmt):
        ints = [v for v in stmt.compile().params.values() if isinstance(v, int)]
        key_id, user_id = ints[0], ints[1]
        found = (key_id, user_id) in self._rows
        row = SimpleNamespace(id=key_id, expires_at=self._rows[(key_id, user_id)],
                              data=self.account) if found else None
        return SimpleNamespace(first=lambda: row)

    async def commit(self):
        self.commits += 1


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL)
    session = _Session({
        (5, 42): None,
        (6, 42): datetime.utcnow() - timedelta(seconds=5),
        (7, 42): datetime.utcnow() + timedelta(days=1),
        (8, 43): None,
    })
    app = create_app()

    async def _db():
        yield session

    app.dependency_overrides[get_db] = _db
    c = TestClient(app)
    c.session = session
    return c


@pytest.mark.parametrize("user_id,key_id,active", [
    (42, 5, True),       # live, no expiry
    (42, 7, True),       # live, expires later
    (42, 6, False),      # expired
    (42, 9, False),      # revoked: the row is gone
    (42, 8, False),      # someone else's key
])
def test_the_door_answers_whether_the_key_is_live(client, user_id, key_id, active):
    r = client.get(f"/internal/users/{user_id}/api-keys/{key_id}",
                   headers={"X-Internal-Secret": INTERNAL})
    assert r.status_code == 200, r.text
    assert r.json() == {"active": active}
    assert client.session.commits == 0, "a read: no last-used stamp"


def test_a_key_of_an_account_that_is_being_deleted_is_not_live(client):
    client.session.account = {"deletion": {"requested_at": "2026-12-24T09:00:00.000000Z"}}
    r = client.get("/internal/users/42/api-keys/5", headers={"X-Internal-Secret": INTERNAL})
    assert r.json() == {"active": False}


def test_the_door_needs_the_internal_secret(client):
    assert client.get("/internal/users/42/api-keys/5").status_code == 403
    assert client.get("/internal/users/42/api-keys/5",
                      headers={"X-Internal-Secret": "wrong"}).status_code == 403


def test_a_non_numeric_id_is_refused(client):
    r = client.get("/internal/users/42/api-keys/abc", headers={"X-Internal-Secret": INTERNAL})
    assert r.status_code == 422
