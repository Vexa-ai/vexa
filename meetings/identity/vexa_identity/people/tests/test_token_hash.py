"""A key and a session are found by the hash of their value (MIGRATION-0013); no database.

A fake session answers by the column each lookup names, so these tests see whether the hash or the
value was asked for. The same behaviour on real Postgres, the fill and the erase are in
`test_token_hash_pg.py`.
"""
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import DBAPIError

from vexa_identity import erase_key_values
from vexa_identity import token_scope
from vexa_identity import db as app_db
from vexa_identity.validation import doors as validate_mod
from vexa_identity.db import get_db
from vexa_identity.app import create_app
from vexa_identity.schema import sync as sync_mod
from vexa_identity.schema.models import APIToken, User
from vexa_identity.people.key_hash import token_hash

INTERNAL = "internal-secret-for-tests"
SESSION_SECRET = "terminal-session-secret-for-tests"
ADMIN = "admin-token-for-tests-0123456789"
KEY = "vxa_bot_key-for-tests"


class _Result:
    def __init__(self, row):
        self._row = row

    def first(self):
        return self._row

    def scalars(self):
        return _Result(self._row[0] if self._row else None)


class _Savepoint:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Session:
    """`api_tokens` as rows; a lookup is answered by the column its WHERE clause names."""

    def __init__(self, *, fill_fails=False):
        self.user = User(id=42, email="ada@example.com", max_concurrent_bots=2, data={})
        self.rows, self.asked, self.filled, self.fill_fails = [], [], [], fill_fails
        self.hashed_meanwhile = False

    def get_bind(self):
        dialect = type("D", (), {"name": "postgresql"})()
        return type("B", (), {"dialect": dialect})()

    def begin_nested(self):
        return _Savepoint()

    async def get(self, model, ident):
        return self.user if model is User and ident == 42 else None

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        if stmt is validate_mod.HASH_ON_USE:
            if self.fill_fails:
                raise DBAPIError("UPDATE", {}, Exception("lock not available"))
            self.filled.append(params)
            next(r for r in self.rows if r.id == params["id"]).token_hash = params["hash"]
        if "FROM api_tokens" in sql and "SELECT" == sql[:6]:
            bound = stmt.compile().params
            by_hash = "token_hash_1" in bound
            self.asked.append("hash" if by_hash else "value")
            row = next((r for r in self.rows if (
                r.token_hash == bound["token_hash_1"] if by_hash
                else r.token == bound["token_1"])), None)
            if by_hash and self.hashed_meanwhile:
                self.rows[0].token_hash = token_hash(self.rows[0].token)
            return _Result((row, self.user) if row else None)
        return _Result((self.user,))

    def add(self, obj):
        obj.id = len(self.rows) + 1
        self.rows.append(obj)

    async def commit(self):
        pass

    async def rollback(self):
        pass


@pytest.fixture()
def world(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL)
    monkeypatch.setenv("VEXA_TERMINAL_SESSION_SECRET", SESSION_SECRET)
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN)
    monkeypatch.setenv("DEV_MODE", "false")
    monkeypatch.delenv("VEXA_ADMIN_EMAILS", raising=False)
    session = _Session()
    app = create_app()

    async def _db():
        yield session

    app.dependency_overrides[get_db] = _db
    return TestClient(app), session


def _row(session, *, hashed, **fields):
    row = APIToken(token=KEY, token_hash=token_hash(KEY) if hashed else None, user_id=42,
                   scopes=["bot"], **fields)
    session.add(row)
    return row


def _validate(client, value):
    return client.post("/internal/validate", json={"token": value}, headers={"X-Internal-Secret": INTERNAL})


# --- the function --------------------------------------------------------------------------------

def test_the_hash_is_sha_256_in_hex():
    assert token_hash("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_a_generated_value_has_the_randomness_a_fast_hash_relies_on():
    value = token_scope.generate_prefixed_token("bot")
    random_part = value.removeprefix("vxa_bot_")
    assert len(random_part) == 32 and random_part.isalnum() and random_part.isascii()
    assert 62 ** len(random_part) > 2 ** 190
    assert token_scope.generate_prefixed_token("bot") != value


# --- what is written, what is answered -----------------------------------------------------------

def test_a_new_key_is_stored_with_its_hash_and_validates_by_it(world):
    client, session = world
    made = client.post("/admin/users/42/tokens?scopes=bot", headers={"X-Admin-API-Key": ADMIN})
    assert made.status_code == 201, made.text
    value = made.json()["token"]
    assert set(made.json()) == {"id", "token", "user_id", "scopes"}
    assert session.rows[0].token_hash == token_hash(value)
    assert _validate(client, value).json()["credential_class"] == "key"
    assert session.asked == ["hash"]


def test_a_session_is_stored_with_its_hash_and_validates_by_it(world):
    client, session = world
    made = client.post("/internal/sessions", json={"user_id": 42}, headers={
        "X-Internal-Secret": INTERNAL, "X-Terminal-Session-Secret": SESSION_SECRET})
    assert made.status_code == 201, made.text
    value = made.json()["token"]
    assert session.rows[0].token_hash == token_hash(value)
    assert _validate(client, value).json()["credential_class"] == "session"
    assert session.asked == ["hash"]


# --- lookups -------------------------------------------------------------------------------------

def test_a_row_without_a_hash_validates_once_by_value_and_then_by_hash(world):
    client, session = world
    row = _row(session, hashed=False)
    assert _validate(client, KEY).status_code == 200
    assert session.asked == ["hash", "value"]
    assert session.filled == [{"hash": token_hash(KEY), "id": row.id}]
    session.asked.clear()
    assert _validate(client, KEY).status_code == 200
    assert session.asked == ["hash"] and len(session.filled) == 1


def test_a_key_another_request_hashes_between_the_two_reads_still_validates(world):
    client, session = world
    _row(session, hashed=False)
    session.hashed_meanwhile = True
    assert _validate(client, KEY).status_code == 200
    assert session.asked == ["hash", "value"] and session.filled == []


def test_a_hash_that_cannot_be_stored_never_fails_the_answer(world, caplog):
    client, session = world
    session.fill_fails = True
    _row(session, hashed=False)
    with caplog.at_level(logging.DEBUG):
        assert _validate(client, KEY).status_code == 200
    assert KEY not in caplog.text and token_hash(KEY) not in caplog.text


def test_the_user_tier_finds_a_key_the_same_way(world):
    client, session = world
    _row(session, hashed=False)
    for _ in range(2):
        assert client.get("/user/webhook", headers={"X-API-Key": KEY}).status_code == 200
    assert session.asked == ["hash", "value", "hash"]
    assert client.get("/user/webhook", headers={"X-API-Key": "vxa_bot_nobody"}).status_code == 403


@pytest.mark.parametrize("hashed", [True, False])
def test_an_expired_key_is_refused_as_expired(world, hashed):
    client, session = world
    _row(session, hashed=hashed, expires_at=datetime.utcnow() - timedelta(seconds=1))
    r = _validate(client, KEY)
    assert (r.status_code, r.json()["detail"]) == (401, "Token expired")


def test_an_unknown_key_is_refused(world):
    client, session = world
    _row(session, hashed=True)
    r = _validate(client, "vxa_bot_nobody")
    assert (r.status_code, r.json()["detail"]) == (401, "Invalid token")


def test_a_stored_hash_is_not_a_credential(world):
    """Whoever reads an erased table holds nothing a lookup accepts."""
    client, session = world
    _row(session, hashed=True)
    assert _validate(client, token_hash(KEY)).status_code == 401


# --- what never happens --------------------------------------------------------------------------

def test_a_failed_statement_never_quotes_its_parameters():
    app_db.configure("postgresql+asyncpg://u:p@localhost:5432/vexa")
    assert app_db.get_engine().sync_engine.hide_parameters is True


def test_the_hash_index_is_deferred_past_the_convergence_lock(monkeypatch):
    table = APIToken.__table__
    inspector = type("I", (), {"get_table_names": lambda self: ["api_tokens"],
                               "get_indexes": lambda self, t: [{"name": i.name} for i in table.indexes
                                                               if i.name != "ux_api_tokens_token_hash"]})()
    monkeypatch.setattr(sync_mod, "inspect", lambda conn: inspector)
    base = type("B", (), {"metadata": type("M", (), {"sorted_tables": [table]})})
    deferred = []
    sync_mod._sync_indexes(object(), base, deferred)     # a build in-band would need a connection
    assert [i.name for i in deferred] == ["ux_api_tokens_token_hash"]
    from sqlalchemy.dialects import postgresql
    assert sync_mod.concurrent_index_sql(deferred[0], postgresql.dialect()) == (
        "CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS ux_api_tokens_token_hash "
        "ON api_tokens (token_hash)")


def test_nothing_but_an_operator_runs_the_erase():
    source = Path(erase_key_values.__file__).parent
    callers = [p.name for p in source.rglob("*.py")
               if "tests" not in p.parts and "erase_key_values" in p.read_text()
               and p.name not in ("erase_key_values.py", "models.py")]
    assert callers == []


def test_the_erase_says_it_has_no_way_back_and_is_a_dry_run_by_default(monkeypatch, caplog, capsys):
    seen = {}

    async def fake_run(url, *, do_apply, batch):
        seen["apply"] = do_apply
        return {"mode": "dry-run"}

    monkeypatch.setenv("DB_PASSWORD", "x" * 32)
    monkeypatch.setattr(erase_key_values, "run", fake_run)
    with caplog.at_level(logging.WARNING):
        assert erase_key_values.main([]) == 0
    assert seen == {"apply": False}
    assert "NO WAY BACK" in caplog.text and "previous release" in caplog.text
