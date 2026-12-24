"""The operator's account and key routes answer the identity.v1 goldens, field for field.

The dashboard signs people in with these (`meetings/clients/dashboard/tests/admin-api-contract.test.ts` feeds
it the same goldens), so a field renamed on either side fails one of the two. No database: a session that
knows one account and its keys.
"""
import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from vexa_identity.app import create_app
from vexa_identity.db import get_db
from vexa_identity.schema.models import APIToken, User

ADMIN = "admin-token-for-tests-0123456789"
GOLDEN = next(p for p in Path(__file__).resolve().parents
              if (p / "meetings" / "identity").is_dir()) / "meetings/shared/contracts/identity.v1/golden"


def _golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


PATHS, ACCOUNT, KEYS = _golden("AdminPaths.all"), _golden("AdminAccount.member"), _golden("AdminKeys.member")


class _Session:
    def __init__(self):
        when = lambda text: datetime.fromisoformat(text) if text else None  # noqa: E731
        self.account = User(**ACCOUNT)
        self.keys = [APIToken(**{k: key[k] for k in ("id", "user_id", "scopes", "name")}, kind="key",
                              **{k: when(key[k]) for k in ("created_at", "last_used_at", "expires_at")})
                     for key in KEYS]
        self.added, self.deleted = [], []

    async def get(self, model, key):
        rows = [self.account] if model is User else self.keys if model is APIToken else []
        return next((row for row in rows if row.id == key), None)

    async def execute(self, stmt):
        rows = self.keys if "api_tokens" in str(stmt) else [self.account]
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows, first=lambda: rows[0]))

    def add(self, row):
        row.id = _golden("AdminKeyMinted.sign-in")["id"]
        self.added.append(row)

    async def delete(self, row):
        self.deleted.append(row)

    async def commit(self):
        pass


@pytest.fixture()
def session():
    return _Session()


@pytest.fixture()
def api(monkeypatch, session):
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN)
    app = create_app()

    async def _db():
        yield session

    app.dependency_overrides[get_db] = _db
    return TestClient(app, headers={"X-Admin-API-Key": ADMIN})


def _path(shape, **ids):
    return PATHS[shape].format(**{"user_id": ACCOUNT["id"], **ids})


def test_the_account_of_an_id_and_of_an_address(api):
    assert api.get(_path("AdminAccount")).json() == ACCOUNT
    assert api.get(_path("AdminAccountByEmail", email=ACCOUNT["email"])).json() == ACCOUNT


def test_asking_for_an_address_that_has_an_account_answers_it(api):
    answer = api.post(_path("AdminAccountCreate"), json=_golden("AdminAccountCreate.member"))
    assert (answer.status_code, answer.json()) == (200, ACCOUNT)


def test_a_sign_in_mints_the_key_it_asks_for(api, session):
    asked, golden = _golden("AdminKeyMint.sign-in"), _golden("AdminKeyMinted.sign-in")
    answer = api.post(_path("AdminKeys"), params=asked)
    assert answer.status_code == 201, answer.text
    assert answer.json() == {**golden, "token": session.added[0].token}
    (key,) = session.added
    assert key.name == asked["name"] and key.scopes == asked["scopes"].split(",")
    assert round((key.expires_at - key.created_at).total_seconds()) == int(asked["expires_in"])


def test_the_accounts_keys(api):
    assert api.get(_path("AdminKeys")).json() == KEYS


def test_a_key_is_revoked(api, session):
    assert api.delete(_path("AdminKey", key_id=KEYS[0]["id"])).status_code == 204
    assert session.deleted == [session.keys[0]]
