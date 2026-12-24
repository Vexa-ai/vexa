"""`POST /admin/users/{id}/terms`: the operator's site records an acceptance; the account's own key cannot.

Same testcontainers-PG harness as O-STACK-3 (skips without docker).
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from vexa_identity import db as app_db
from vexa_identity.app import create_app
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker
from test_stack_admin_api import ADMIN_TOKEN, INTERNAL_SECRET, _admin, _dispose_async_engine

pytestmark = requires_docker
V = "2027-01-15"


@pytest.fixture()
def client(pg_url, pg_async_url, monkeypatch):
    sync_engine = create_engine(pg_url)
    Base.metadata.drop_all(sync_engine)
    ensure_schema_sync(sync_engine, Base)
    sync_engine.dispose()
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_DEFAULT", "true")
    monkeypatch.setenv("VEXA_CAPTURE_SIGNAL_TERMS", V)
    app_db.configure(pg_async_url)
    with TestClient(create_app()) as c:
        yield c
    _dispose_async_engine()


def _taped(client, uid):
    return client.get(f"/internal/users/{uid}/bot-context",
                      headers={"X-Internal-Secret": INTERNAL_SECRET}).json()["capture_signal"]


def test_an_acceptance_is_kept_once_and_lets_the_account_be_taped(client):
    uid = client.post("/admin/users", headers=_admin(), json={"email": "terms@example.test"}).json()["id"]
    door = f"/admin/users/{uid}/terms"
    assert _taped(client, uid) is False
    first = client.post(door, headers=_admin(), json={"version": V})
    assert first.status_code == 200, first.text
    at = first.json()["data"]["terms_accepted"][V]
    assert client.post(door, headers=_admin(), json={"version": V}).json()["data"]["terms_accepted"] == {V: at}
    assert _taped(client, uid) is True


def test_nobody_but_the_operator_records_one(client):
    uid = client.post("/admin/users", headers=_admin(), json={"email": "terms@example.test"}).json()["id"]
    key = client.post(f"/admin/users/{uid}/tokens?scopes=bot,tx", headers=_admin()).json()["token"]
    for headers in ({}, {"X-API-Key": key}, {"X-Admin-API-Key": key}):
        assert client.post(f"/admin/users/{uid}/terms", headers=headers, json={"version": V}).status_code in (401, 403)
    assert client.post("/admin/users/999999/terms", headers=_admin(), json={"version": V}).status_code == 404
    assert _taped(client, uid) is False
