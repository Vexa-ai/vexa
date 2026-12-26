"""The operator's key mint answers a lifetime below one second, or past the last date an expiry can hold, with 422,
in the body and in the query, and still mints any between them."""
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from vexa_identity.app import create_app
from vexa_identity.db import get_db
from vexa_identity.schema.models import User

ADMIN = "admin-token-for-tests-0123456789"
TOO_LONG = 10 ** 15


class _Db:
    def __init__(self):
        self.added = []

    async def get(self, model, ident):
        return User(id=ident, email="ada@example.com", data={})

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        for i, obj in enumerate(self.added, start=1):
            obj.id = i


@pytest.fixture()
def mint(monkeypatch):
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN)
    db = _Db()

    async def _db():
        yield db

    app = create_app()
    app.dependency_overrides[get_db] = _db
    client = TestClient(app)

    def post(**kw):
        return client.post("/admin/users/42/tokens", headers={"X-Admin-API-Key": ADMIN}, **kw)

    post.db = db
    return post


def test_a_lifetime_past_the_bound_in_the_body_is_refused(mint):
    answer = mint(json={"scopes": ["bot"], "expires_in": TOO_LONG})
    assert answer.status_code == 422, answer.text
    assert mint.db.added == []


def test_a_lifetime_past_the_bound_in_the_query_is_refused(mint):
    answer = mint(params={"scopes": "bot", "expires_in": TOO_LONG})
    assert answer.status_code == 422, answer.text
    assert mint.db.added == []


@pytest.mark.parametrize("seconds", [0, -1, -3600])
@pytest.mark.parametrize("where", ["json", "params"])
def test_a_lifetime_below_one_second_is_refused(mint, where, seconds):
    answer = mint(**{where: {"scopes": ["bot"], "expires_in": seconds}})
    assert answer.status_code == 422, answer.text
    assert mint.db.added == []


def test_a_mint_that_names_no_lifetime_makes_a_key_with_no_end(mint):
    assert mint(params={"scopes": "bot"}).status_code == 201
    assert mint.db.added[0].expires_at is None


@pytest.mark.parametrize("years", [100, 1000])
def test_a_long_lifetime_that_fits_still_mints_a_key_that_ends_then(mint, years):
    seconds = years * 365 * 24 * 3600
    answer = mint(json={"scopes": ["bot"], "expires_in": seconds})
    assert answer.status_code == 201, answer.text
    (tok,) = mint.db.added
    expected = datetime.utcnow() + timedelta(seconds=seconds)
    assert abs((tok.expires_at - expected).total_seconds()) < 60
