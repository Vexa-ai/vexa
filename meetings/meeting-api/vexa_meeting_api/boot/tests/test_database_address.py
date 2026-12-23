"""The database address composed from DB_* carries any password through to the driver unchanged."""
from __future__ import annotations

import pytest

from vexa_meeting_api.boot.settings import database_url


@pytest.mark.parametrize("password", ["plain", "p@ss:w/ord?x#y", "50%25 off", "a+b c&d=e", "пароль"])
def test_the_password_reaches_the_driver_as_it_was_set(monkeypatch, password):
    # The driver's own parser: in the production group (the image); the dev-only env skips.
    make_url = pytest.importorskip("sqlalchemy.engine").make_url
    monkeypatch.delenv("DATABASE_URL", raising=False)
    for key, value in {"DB_HOST": "db.internal", "DB_PORT": "6432", "DB_NAME": "vexa",
                       "DB_USER": "vexa@tenant", "DB_PASSWORD": password}.items():
        monkeypatch.setenv(key, value)
    url = make_url(database_url())
    assert (url.username, url.password) == ("vexa@tenant", password)
    assert (url.host, url.port, url.database) == ("db.internal", 6432, "vexa")


def test_an_explicit_address_is_taken_as_it_is(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p%40@h/db")
    assert database_url() == "postgresql+asyncpg://u:p%40@h/db"
