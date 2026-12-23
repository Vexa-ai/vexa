"""MIGRATION-0013 on real Postgres (docker): the hash column, the fill, the way back and the erase.

`_previous_*` are the previous release's own statements on this table: it finds a key by its value
and inserts a row that names no hash. They must keep working on the changed database until an operator
erases the values, and must find nothing afterwards.
"""
import asyncio
import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text

from vexa_identity import erase_key_values
from vexa_identity import db as app_db
from vexa_identity.app import create_app
from vexa_identity.schema import sync as sync_mod
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync
from vexa_identity.people.key_hash import token_hash
from conftest import requires_docker
from test_stack_admin_api import ADMIN_TOKEN, INTERNAL_SECRET, _admin, _dispose_async_engine

pytestmark = requires_docker
SESSION_SECRET = "terminal-session-secret-for-tests"


@pytest.fixture()
def db(pg_url):
    engine = create_engine(pg_url)
    Base.metadata.drop_all(engine)
    ensure_schema_sync(engine, Base)
    yield engine
    engine.dispose()


@pytest.fixture()
def client(db, pg_async_url, monkeypatch):
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)
    monkeypatch.setenv("VEXA_TERMINAL_SESSION_SECRET", SESSION_SECRET)
    monkeypatch.setenv("DEV_MODE", "false")
    monkeypatch.setenv("DATABASE_URL", pg_async_url)
    app_db.configure(pg_async_url)
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c
    _dispose_async_engine()


def _sql(db, statement, **params):
    with db.begin() as conn:
        result = conn.execute(text(statement), params)
        return result.all() if result.returns_rows else None


def _user(db):
    return _sql(db, "INSERT INTO users (email) VALUES ('ada@example.test') RETURNING id")[0][0]


def _to_previous_schema(db):
    _sql(db, "ALTER TABLE api_tokens DROP COLUMN token_hash")
    _sql(db, "ALTER TABLE api_tokens ALTER COLUMN token SET NOT NULL")


def _previous_insert(db, uid, value, expires_at=None):
    _sql(db, "INSERT INTO api_tokens (token, user_id, scopes, name, created_at, expires_at, kind) "
             "VALUES (:t, :u, '{bot}', NULL, now(), :e, 'key')", t=value, u=uid, e=expires_at)


def _previous_finds(db, value):
    return len(_sql(db, "SELECT id FROM api_tokens WHERE token = :t", t=value)) == 1


def _stored(db):
    return _sql(db, "SELECT token, token_hash FROM api_tokens ORDER BY id")


def _new_key(client, uid):
    r = client.post(f"/admin/users/{uid}/tokens?scopes=bot", headers=_admin())
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _new_session(client, uid):
    r = client.post("/internal/sessions", json={"user_id": uid}, headers={
        "X-Internal-Secret": INTERNAL_SECRET, "X-Terminal-Session-Secret": SESSION_SECRET})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _validate(client, value):
    r = client.post("/internal/validate", json={"token": value}, headers={"X-Internal-Secret": INTERNAL_SECRET})
    return r.status_code, r.json().get("credential_class") or r.json()["detail"]


def _erase(capsys, *args):
    """The command's exit code and the one JSON line it prints."""
    capsys.readouterr()
    code = erase_key_values.main(list(args))
    return code, json.loads(capsys.readouterr().out)


def _index_valid(db):
    return _sql(db, "SELECT indisunique AND indisvalid FROM pg_index "
                    "WHERE indexrelid = to_regclass('ux_api_tokens_token_hash')") == [(True,)]


def test_an_existing_database_gains_the_column_the_hashes_and_the_index(db, monkeypatch):
    monkeypatch.setattr(sync_mod, "TOKEN_HASH_BATCH", 2)        # five rows: more than one batch
    _to_previous_schema(db)
    uid = _user(db)
    values = [f"vxa_bot_{n}_\u00e9" for n in range(5)]
    for value in values:
        _previous_insert(db, uid, value)

    trail = []
    event.listen(db, "before_cursor_execute", lambda c, cur, stmt, *a: trail.append(stmt))
    event.listen(db, "commit", lambda conn: trail.append("<COMMIT>"))
    ensure_schema_sync(db, Base)

    assert _stored(db) == [(v, token_hash(v)) for v in values]  # Postgres and Python hash alike
    assert _index_valid(db)
    at = lambda part: next(i for i, s in enumerate(trail) if part in s)
    add, fill, build = at('ADD COLUMN "token_hash"'), at("UPDATE api_tokens SET token_hash"), at(
        "CREATE UNIQUE INDEX CONCURRENTLY")
    assert "<COMMIT>" in trail[add:fill] and fill < build, "filled or indexed under the lock"


def test_the_fill_run_twice_writes_nothing_the_second_time(db):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")
    ensure_schema_sync(db, Base)
    before = _sql(db, "SELECT xmin::text, token_hash FROM api_tokens")
    ensure_schema_sync(db, Base)
    assert _sql(db, "SELECT xmin::text, token_hash FROM api_tokens") == before


def test_the_fill_skips_a_row_in_use_and_a_later_one_hashes_it(db):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")
    _previous_insert(db, uid, "vxa_bot_b")
    with db.connect() as holder:
        tx = holder.begin()
        holder.execute(text("SELECT 1 FROM api_tokens WHERE token = 'vxa_bot_a' FOR UPDATE"))
        ensure_schema_sync(db, Base)
        tx.rollback()
    assert _stored(db) == [("vxa_bot_a", None), ("vxa_bot_b", token_hash("vxa_bot_b"))]
    ensure_schema_sync(db, Base)
    assert _stored(db)[0] == ("vxa_bot_a", token_hash("vxa_bot_a"))


def test_a_row_the_previous_release_writes_validates_and_is_hashed_on_use(client, db):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")
    _previous_insert(db, uid, "vxa_bot_b")
    assert _validate(client, "vxa_bot_a") == (200, "key")
    assert client.get("/user/webhook", headers={"X-API-Key": "vxa_bot_b"}).status_code == 200
    assert _stored(db) == [(v, token_hash(v)) for v in ("vxa_bot_a", "vxa_bot_b")]
    assert _validate(client, "vxa_bot_a") == (200, "key")


def test_a_locked_row_without_a_hash_still_validates(client, db):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")
    with db.connect() as holder:
        tx = holder.begin()
        holder.execute(text("SELECT 1 FROM api_tokens FOR UPDATE"))
        assert _validate(client, "vxa_bot_a") == (200, "key")
        tx.rollback()


def test_new_expired_and_unknown_keys_and_sessions(client, db):
    uid = _user(db)
    assert _validate(client, _new_key(client, uid)) == (200, "key")
    assert _validate(client, _new_session(client, uid)) == (200, "session")
    _previous_insert(db, uid, "vxa_bot_old", expires_at=datetime.utcnow() - timedelta(days=1))
    assert _validate(client, "vxa_bot_old") == (401, "Token expired")
    assert _validate(client, "vxa_bot_nobody") == (401, "Invalid token")


def test_the_previous_release_finds_every_key_on_the_changed_database(client, db):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_before")
    ensure_schema_sync(db, Base)
    values = ["vxa_bot_before", _new_key(client, uid), _new_session(client, uid)]
    assert all(_previous_finds(db, v) for v in values)
    _previous_insert(db, uid, "vxa_bot_after")                   # and it can still make keys
    assert _validate(client, "vxa_bot_after") == (200, "key")


def test_the_erase_counts_by_default_and_erases_only_when_told(client, db, capsys, caplog):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")                       # no hash when the erase starts
    values = ["vxa_bot_a", _new_key(client, uid), _new_session(client, uid)]
    before = _stored(db)

    assert _erase(capsys) == (0, {"mode": "dry-run", "before": {"rows": 3, "stored_values": 3}})
    assert _stored(db) == before

    code, report = _erase(capsys, "--apply", "--batch", "2")
    assert (code, report["erased"], report["after"]) == (0, 3, {"rows": 3, "stored_values": 0})
    assert _stored(db) == [(None, token_hash(v)) for v in values]
    assert [_validate(client, v)[0] for v in values] == [200, 200, 200]
    assert not any(_previous_finds(db, v) for v in values)       # no way back
    assert not any(s in str(report) + caplog.text for v in values for s in (v, token_hash(v)))

    assert _erase(capsys, "--apply")[1]["erased"] == 0           # again: nothing left to erase


def test_after_the_erase_no_release_can_store_a_value(client, db):
    uid = _user(db)
    assert erase_key_values.main(["--apply"]) == 0
    key, session = _new_key(client, uid), _new_session(client, uid)
    _previous_insert(db, uid, "vxa_bot_a")
    assert _stored(db) == [(None, token_hash(v)) for v in (key, session, "vxa_bot_a")]
    assert (_validate(client, key), _validate(client, session)) == ((200, "key"), (200, "session"))
    ensure_schema_sync(db, Base)                                 # a later start changes nothing
    assert _validate(client, key) == (200, "key")


def test_the_erase_refuses_without_the_unique_index_on_the_hash(client, db, caplog):
    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")
    _sql(db, "DROP INDEX ux_api_tokens_token_hash")
    assert erase_key_values.main(["--apply"]) == 1
    assert "ux_api_tokens_token_hash" in caplog.text
    assert _stored(db) == [("vxa_bot_a", None)]


def test_the_async_convergence_fills_too(db, pg_async_url):
    from sqlalchemy.ext.asyncio import create_async_engine

    uid = _user(db)
    _previous_insert(db, uid, "vxa_bot_a")

    async def converge():
        engine = create_async_engine(pg_async_url)
        try:
            await sync_mod.ensure_schema(engine, Base)
        finally:
            await engine.dispose()

    asyncio.run(converge())
    assert _stored(db) == [("vxa_bot_a", token_hash("vxa_bot_a"))]
