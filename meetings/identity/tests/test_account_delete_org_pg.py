"""Deleting an account erases what identity stores about the person, their org of one included (docker).

A company org is never removed by an account delete, whoever its member was.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from vexa_identity import db as app_db
from vexa_identity.accounts import erasure
from vexa_identity.app import create_app
from vexa_identity.schema.models import Base, DEFAULT_ORG_ID
from vexa_identity.schema.sync import ensure_schema_sync
from conftest import requires_docker
from test_stack_admin_api import ADMIN_TOKEN, INTERNAL_SECRET, _admin, _dispose_async_engine

pytestmark = requires_docker


@pytest.fixture()
def client(pg_url, pg_async_url, monkeypatch):
    engine = create_engine(pg_url)
    Base.metadata.drop_all(engine)
    ensure_schema_sync(engine, Base)
    engine.dispose()
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)
    monkeypatch.setenv("DEV_MODE", "false")
    monkeypatch.setenv("MEETING_API_URL", "http://meeting-api:8080")

    async def erased(_user_id):
        return None

    monkeypatch.setattr(erasure, "erase_meetings", erased)
    app_db.configure(pg_async_url)
    with TestClient(create_app()) as c:
        yield c
    _dispose_async_engine()


def _run(pg_url, sql, **params):
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        result = conn.execute(text(sql), params)
        out = result.scalar() if result.returns_rows else None
    engine.dispose()
    return out


def _account(pg_url, email):
    return _run(pg_url, "INSERT INTO users (email, max_concurrent_bots, data) "
                        "VALUES (:e, 3, '{}'::jsonb) RETURNING id", e=email)


def _org(pg_url, oid, kind, uid):
    _run(pg_url, "INSERT INTO orgs (id, name, kind, policy_source, data) "
                 "VALUES (:o, 'Org', :k, '_global', '{}'::jsonb)", o=oid, k=kind)
    _run(pg_url, "INSERT INTO org_members (org_id, user_id, role) VALUES (:o, :u, 'admin')", o=oid, u=uid)
    _run(pg_url, "UPDATE users SET org_id = :o WHERE id = :u", o=oid, u=uid)


def _count(pg_url, table, where, **params):
    return _run(pg_url, f"SELECT count(*) FROM {table} WHERE {where}", **params)


def test_an_individual_account_takes_its_org_of_one_and_every_row_with_it(client, pg_url):
    uid, other = _account(pg_url, "solo@example.test"), _account(pg_url, "other@example.test")
    _org(pg_url, f"p-{uid}", "personal", uid)
    _org(pg_url, f"p-{other}", "personal", other)
    client.post(f"/admin/users/{uid}/tokens?scopes=bot", headers=_admin())
    _run(pg_url, "INSERT INTO meetings (id, user_id, platform, status) VALUES (9001, :u, 'jitsi', 'completed')", u=uid)

    r = client.delete(f"/admin/users/{uid}", headers=_admin())

    assert r.status_code == 204, r.text
    assert _count(pg_url, "orgs", "id = :o", o=f"p-{uid}") == 0
    for table, column in (("org_members", "user_id"), ("api_tokens", "user_id"), ("meetings", "user_id"),
                          ("person_photos", "user_id"), ("users", "id")):
        assert _count(pg_url, table, f"{column} = :u", u=uid) == 0, table
    assert _count(pg_url, "orgs", "id = :o", o=f"p-{other}") == 1     # nobody else's org of one


def test_a_company_org_stays_when_its_member_is_deleted(client, pg_url):
    uid = _account(pg_url, "member@example.test")
    _org(pg_url, "org-b", "org", uid)
    assert client.delete(f"/admin/users/{uid}", headers=_admin()).status_code == 204
    assert _count(pg_url, "orgs", "id IN ('org-b', :d)", d=DEFAULT_ORG_ID) == 2
    assert _count(pg_url, "org_members", "org_id = 'org-b'") == 0     # the person's membership goes
