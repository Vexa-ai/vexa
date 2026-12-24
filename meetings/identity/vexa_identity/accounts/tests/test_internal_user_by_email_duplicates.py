"""GET /internal/users/by-email/{email} on a database that already holds case-variant duplicates.

Two rows can match one address (`Anna@acme.test`, then `anna@acme.test` made before writes were
folded). The door must answer the same account every other lookup by address answers: the oldest
row. No database: `get_db` is overridden with a session that matches rows the way the SQL does
and, like a plan with no ORDER BY, may hand them back newest first.
"""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_identity.app import create_app
from vexa_identity.db import get_db

INTERNAL = "internal-secret-for-tests"


class _Session:
    """Rows matched on the folded address the statement carries. Without `ORDER BY users.id` the
    rows come back newest first, one order a real plan is free to choose."""

    def __init__(self, rows):
        self._rows = rows

    async def execute(self, stmt):
        values = stmt.compile().params.values()
        wanted = {w for v in values for w in (v if isinstance(v, (list, tuple)) else [v]) if isinstance(w, str)}
        found = [r for r in self._rows if r.email.lower() in wanted]
        ordered = "ORDER BY users.id" in str(stmt)
        found.sort(key=lambda r: r.id, reverse=not ordered)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: found[0] if found else None))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL)
    session = _Session([SimpleNamespace(id=11, email="Anna@acme.test"),
                        SimpleNamespace(id=12, email="anna@acme.test")])
    app = create_app()

    async def _db():
        yield session

    app.dependency_overrides[get_db] = _db
    return TestClient(app)


@pytest.mark.parametrize("asked", ["anna@acme.test", "Anna@acme.test", "ANNA@ACME.TEST"])
def test_the_door_answers_the_oldest_of_case_variant_rows(client, asked):
    r = client.get(f"/internal/users/by-email/{asked}", headers={"X-Internal-Secret": INTERNAL})
    assert r.status_code == 200, r.text
    assert r.json() == {"id": 11}
