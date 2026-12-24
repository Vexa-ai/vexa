"""Account delete asks meeting-api to erase the person's meetings and files first (``account_erase``).

No database needed: the client is driven over a mock transport, the route over a scripted session."""
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from vexa_identity.accounts import erasure as account_erase
from vexa_identity.db import get_db
from vexa_identity.app import create_app

SECRET, ADMIN = "erase-internal-secret", "erase-admin-token"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_SECRET", SECRET)
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN)
    monkeypatch.setenv("MEETING_API_URL", "http://meeting-api:8080/")


def _erase(answer):
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json={})

    seen.append(asyncio.run(account_erase.erase_meetings(7, transport=httpx.MockTransport(handler))))
    return seen


def test_the_person_is_named_to_meeting_api_with_the_internal_secret():
    request, erased = _erase(200)
    assert erased is True
    assert (request.method, str(request.url)) == ("POST", "http://meeting-api:8080/internal/users/7/erase")
    assert request.headers["X-Internal-Secret"] == SECRET


@pytest.mark.parametrize("answer,refusal", [
    (500, 502), (503, 502), (404, 502), (401, 502), (202, 502), (409, 409),
    (httpx.ConnectError("down"), 502), (httpx.ReadTimeout("slow"), 502)])
def test_anything_but_a_confirmation_refuses(answer, refusal):
    with pytest.raises(HTTPException) as e:
        _erase(answer)
    assert e.value.status_code == refusal
    assert "not deleted" in e.value.detail


def test_without_meeting_api_nothing_is_asked_and_the_log_says_the_files_stay(monkeypatch, caplog):
    monkeypatch.delenv("MEETING_API_URL")
    with caplog.at_level(logging.WARNING, logger="admin_api"):
        assert _erase(RuntimeError("must not be called")) == [False]
    assert "recording files of user 7 stay" in caplog.text


class _Session:
    """Answers the user lookup, then records what the route does."""

    def __init__(self, log):
        self.log = log

    async def execute(self, statement):
        sql = str(statement).split()
        self.log.append(sql[0] + (" " + sql[2] if sql[0] == "DELETE" else ""))
        user = SimpleNamespace(id=7, data={}, org_id=None, email="p@example.com")
        return SimpleNamespace(
            scalar_one_or_none=lambda: user if "FROM users" in str(statement) else None,
            all=lambda: [(41,)])

    async def delete(self, _row):
        self.log.append("DELETE user")

    async def rollback(self):
        self.log.append("rollback")

    async def commit(self):
        self.log.append("commit")


@pytest.fixture()
def route(monkeypatch):
    log = []

    async def session():
        yield _Session(log)

    app = create_app()
    app.dependency_overrides[get_db] = session

    def call(confirm, known=True):
        async def erase(user_id, **_):
            log.append(f"erase {user_id}")
            if not confirm:
                raise HTTPException(502, detail="not deleted")
            return known

        monkeypatch.setattr(account_erase, "erase_meetings", erase)
        return TestClient(app).delete("/admin/users/7", headers={"X-Admin-API-Key": ADMIN}), log

    return call


def test_the_files_are_erased_before_any_row_that_names_them(route):
    r, log = route(True)
    assert r.status_code == 204, r.text
    asked = log.index("erase 7")
    assert log[asked - 1] == "rollback", "no transaction is open while meeting-api erases"
    assert not [step for step in log[:asked] if step.startswith("DELETE")]
    assert "DELETE meetings" in log[asked:] and log[-1] == "commit"


def test_unconfirmed_nothing_is_deleted_and_a_retry_goes_through(route):
    r, log = route(False)
    assert r.status_code == 502
    assert log[-1] == "erase 7" and not [step for step in log if step.startswith("DELETE")]
    r, _ = route(True)
    assert r.status_code == 204


def test_the_answer_says_when_the_recording_files_stay(route):
    r, log = route(True, known=False)
    assert (r.status_code, r.content) == (204, b"") and log[-1] == "commit"
    assert r.headers["X-Vexa-Recording-Files"] == "kept"
    r, _ = route(True)
    assert "X-Vexa-Recording-Files" not in r.headers
