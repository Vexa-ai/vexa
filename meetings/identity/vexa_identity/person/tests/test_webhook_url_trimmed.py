"""PUT /user/webhook stores the address it checked: trimmed of the spaces around it.

The address is read back on GET /user/webhook and travels to delivery as it is stored, so it must
be the same text the outbound check accepted.

Offline: the DB session and the caller are stubbed, so no Postgres and no docker.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_identity import db as app_db
from vexa_identity.app import create_app
from vexa_identity.callers import person_key
from vexa_identity.schema.models import User


class _Session:
    def add(self, obj):
        pass

    async def commit(self):
        pass

    async def refresh(self, obj):
        pass


@pytest.fixture()
def person():
    return User(id=7, email="person@example.test", max_concurrent_bots=1, data={})


@pytest.fixture()
def client(monkeypatch, person):
    monkeypatch.setenv("ADMIN_API_TOKEN", "admin-token-for-the-webhook-test")
    app = create_app()

    async def _db():
        yield _Session()

    async def _me():
        return person

    app.dependency_overrides[app_db.get_db] = _db
    app.dependency_overrides[person_key.get_current_user] = _me
    app.dependency_overrides[person_key.get_current_user_for_update] = _me
    with TestClient(app) as c:
        yield c


def test_the_webhook_address_is_stored_and_read_back_trimmed(client, person):
    r = client.put("/user/webhook", json={"webhook_url": "  https://hooks.example.com/x  "})
    assert r.status_code == 200, r.text
    assert person.data["webhook_url"] == "https://hooks.example.com/x"
    assert client.get("/user/webhook").json()["webhook_url"] == "https://hooks.example.com/x"
