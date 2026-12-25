"""Account delete asks meeting-api to erase the person's meetings and files first (``accounts/erasure.py``).

No database needed: the client is driven over a mock transport, the route over a scripted session."""
from __future__ import annotations

import asyncio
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


def _erase(answer, body=None):
    seen = []

    def handler(request):
        seen.append(request)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, json=body or {})

    seen.append(asyncio.run(account_erase.erase_meetings(7, transport=httpx.MockTransport(handler))))
    return seen


def test_the_person_is_named_to_meeting_api_with_the_internal_secret():
    request, _ = _erase(200)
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


def test_meeting_apis_own_reason_reaches_the_caller():
    with pytest.raises(HTTPException) as e:
        _erase(503, {"detail": "it is kept in gcs storage"})
    assert e.value.status_code == 502 and "it is kept in gcs storage" in e.value.detail


class _Session:
    """One account with one meeting; records what the route does."""

    def __init__(self, log, meetings=(41,)):
        self.log, self.meetings, self.held = log, meetings, False
        self.user = SimpleNamespace(id=7, data={}, org_id=None, email="p@example.com")

    async def execute(self, statement):
        sql = str(statement).split()
        self.log.append(sql[0] + (" " + sql[2] if sql[0] == "DELETE" else ""))
        return SimpleNamespace(
            scalar_one_or_none=lambda: self.user if "FROM users" in str(statement) else None,
            scalar_one=lambda: self.held,
            scalars=lambda: SimpleNamespace(all=list),
            all=lambda: [(m,) for m in self.meetings])

    async def delete(self, _row):
        self.log.append("DELETE user")

    async def rollback(self):
        self.log.append("rollback")

    async def commit(self):
        self.log.append("commit")


@pytest.fixture()
def route(monkeypatch):
    log = []
    db = _Session(log)

    async def session():
        yield db

    app = create_app()
    app.dependency_overrides[get_db] = session

    def call(confirm=True, method="DELETE", path="/admin/users/7"):
        async def erase(user_id, **_):
            log.append(f"erase {user_id}")
            if not confirm:
                raise HTTPException(502, detail="the account was not deleted")

        monkeypatch.setattr(account_erase, "erase_meetings", erase)
        return TestClient(app).request(method, path, headers={"X-Admin-API-Key": ADMIN})

    call.log, call.db = log, db
    return call


def test_the_files_are_erased_before_any_row_that_names_them(route):
    r, log = route(), route.log
    assert r.status_code == 204, r.text
    asked = log.index("erase 7")
    assert log[asked - 1] == "rollback", "no transaction is open while meeting-api erases"
    assert "commit" in log[:asked], "the request is recorded before anything is erased"
    assert not [step for step in log[:asked] if step.startswith("DELETE")]
    assert "DELETE meetings" in log[asked:] and log[-1] == "commit"


def test_unconfirmed_no_row_goes_the_failure_is_logged_and_the_request_stays(route, capsys):
    r = route(confirm=False)
    assert r.status_code == 502
    assert "was not deleted" in r.json()["detail"] and "/admin/users/7/deletion" in r.json()["detail"]
    assert not [step for step in route.log if step.startswith("DELETE")]
    stamp = route.db.user.data["deletion"]
    assert stamp["attempts"] == 1 and stamp["last_error"] == "the account was not deleted"
    assert '"event":"account_delete_failed"' in capsys.readouterr().out
    assert route().status_code == 204


@pytest.mark.parametrize("meetings", [(41,), ()])
def test_without_the_address_no_account_is_deleted_and_the_answer_names_the_setting(route, monkeypatch, meetings):
    monkeypatch.delenv("MEETING_API_URL")
    route.db.meetings = meetings
    r = route()
    assert r.status_code == 503 and "MEETING_API_URL is not set" in r.json()["detail"]
    assert "erase 7" not in route.log and "commit" not in route.log and route.db.user.data == {}


def test_a_deployment_stated_to_have_no_meeting_api_deletes_without_asking(route, monkeypatch):
    monkeypatch.delenv("MEETING_API_URL")
    monkeypatch.setenv("VEXA_WITHOUT_MEETINGS", "true")
    route.db.meetings = ()
    r = route()
    assert (r.status_code, r.content) == (204, b"")
    assert "erase 7" not in route.log and "DELETE user" in route.log


def test_an_account_with_meetings_contradicts_that_statement(route, monkeypatch):
    monkeypatch.delenv("MEETING_API_URL")
    monkeypatch.setenv("VEXA_WITHOUT_MEETINGS", "true")
    r = route()
    assert r.status_code == 503 and "has meetings" in r.json()["detail"]
    assert route.db.user.data == {}


def test_the_statement_changes_nothing_where_the_address_is_set(route, monkeypatch):
    monkeypatch.setenv("VEXA_WITHOUT_MEETINGS", "true")
    assert route().status_code == 204 and "erase 7" in route.log


def _watched(monkeypatch, answers):
    """What the watch logs over one round for each entry of ``answers``."""
    logged, rounds = [], iter(answers)
    monkeypatch.setattr(account_erase, "log_event", lambda event, **kw: logged.append((event, kw["fields"])))

    def handler(request):
        assert (request.method, str(request.url)) == ("GET", "http://meeting-api:8080/health")
        answer = next(rounds)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)

    left = [len(answers)]

    async def sleep(_seconds):
        left[0] -= 1
        if not left[0]:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(account_erase.watch_meeting_api(transport=httpx.MockTransport(handler), sleep=sleep))
    return logged


def test_reaching_meeting_api_is_logged_at_the_start_and_at_a_change(monkeypatch):
    down = httpx.ConnectTimeout("refused by the network")
    assert _watched(monkeypatch, [200, 503, down, down, 200]) == [
        ("meeting_api_reachable", {}),
        ("meeting_api_unreachable", {"error_type": "ConnectTimeout"}),
        ("meeting_api_reachable", {})]
    assert _watched(monkeypatch, [down])[0][0] == "meeting_api_unreachable"


def test_without_an_address_nothing_is_watched(monkeypatch):
    monkeypatch.delenv("MEETING_API_URL")
    asyncio.run(account_erase.watch_meeting_api(transport=httpx.MockTransport(lambda r: pytest.fail("asked"))))


def test_under_a_legal_hold_nothing_is_recorded_asked_or_deleted(route):
    route.db.held = True
    r = route()
    assert r.status_code == 409 and "legal hold" in r.json()["detail"]
    assert "erase 7" not in route.log and "commit" not in route.log and route.db.user.data == {}


def test_a_hold_placed_while_the_meetings_are_erased_keeps_every_row(route, monkeypatch):
    answers = iter([False, False, True])   # the request, before the Meeting API is asked, beside the deletion

    async def refuse_if_held(db, user_id, _read=account_erase.refuse_if_held):
        db.held = next(answers)
        await _read(db, user_id)

    monkeypatch.setattr(account_erase, "refuse_if_held", refuse_if_held)
    r = route()
    assert r.status_code == 409 and "legal hold" in r.json()["detail"]
    assert "erase 7" in route.log and not [step for step in route.log if step.startswith("DELETE")]
    assert route.db.user.data["deletion"]["attempts"] == 1
