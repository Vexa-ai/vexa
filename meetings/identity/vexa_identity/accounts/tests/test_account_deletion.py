"""A deletion that failed is kept, tried again and can be withdrawn; the account is closed meanwhile (docker)."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from vexa_identity import db as app_db
from vexa_identity.accounts import deletion, erasure
from vexa_identity.app import create_app
from vexa_identity.schema.models import Base
from vexa_identity.schema.sync import ensure_schema_sync

from conftest import requires_docker
from test_stack_admin_api import ADMIN_TOKEN, INTERNAL_SECRET, _admin, _dispose_async_engine

pytestmark = requires_docker
INTERNAL = {"X-Internal-Secret": INTERNAL_SECRET}


class MeetingApi:
    """The Meeting API as the erase sees it: which accounts it was asked about, and what it answers."""

    def __init__(self):
        self.asked, self.refuse, self.during, self.broken = [], None, None, set()

    async def erase(self, user_id):
        self.asked.append(user_id)
        if self.during:
            await asyncio.to_thread(self.during, user_id)
        if user_id in self.broken:
            raise RuntimeError("not an answer")
        if self.refuse:
            raise HTTPException(self.refuse, detail="the account was not deleted: down")


@pytest.fixture()
def meeting_api(monkeypatch):
    api = MeetingApi()
    monkeypatch.setenv("MEETING_API_URL", "http://meeting-api:8080")
    monkeypatch.setattr(erasure, "erase_meetings", api.erase)
    return api


@pytest.fixture()
def client(pg_url, pg_async_url, monkeypatch, meeting_api):
    engine = create_engine(pg_url)
    Base.metadata.drop_all(engine)
    ensure_schema_sync(engine, Base)
    engine.dispose()
    monkeypatch.setenv("ADMIN_API_TOKEN", ADMIN_TOKEN)
    monkeypatch.setenv("INTERNAL_API_SECRET", INTERNAL_SECRET)
    monkeypatch.setenv("VEXA_TERMINAL_SESSION_SECRET", "terminal")
    app_db.configure(pg_async_url)
    with TestClient(create_app()) as c:
        c.pg_url, c.pg_async_url = pg_url, pg_async_url
        yield c
    _dispose_async_engine()


def _sql(client, statement, **params):
    engine = create_engine(client.pg_url)
    try:
        with engine.begin() as conn:
            result = conn.execute(text(statement), params)
            return [tuple(r) for r in result] if result.returns_rows else []
    finally:
        engine.dispose()


def _user(client, email):
    uid = client.post("/admin/users", headers=_admin(), json={"email": email}).json()["id"]
    _sql(client, "INSERT INTO meetings (user_id, platform, platform_specific_id, status, data) "
                 "VALUES (:u, 'google_meet', 'a-room', 'completed', '{}')", u=uid)
    return uid


def _delete(client, uid):
    return client.delete(f"/admin/users/{uid}", headers=_admin())


def _retry(client, after=timedelta(seconds=deletion.RETRY_AFTER_S + 1)):
    """One round of the loop, as another process makes it."""
    async def go():
        app_db.configure(client.pg_async_url)
        try:
            return await deletion.retry_due(now=datetime.now(timezone.utc) + after)
        finally:
            await app_db.get_engine().dispose()

    tried = asyncio.run(go())
    app_db.configure(client.pg_async_url)
    return tried


def _exists(client, uid):
    return _sql(client, "SELECT count(*) FROM users WHERE id = :u", u=uid) == [(1,)]


def test_a_failed_deletion_is_tried_again_until_it_succeeds(client, meeting_api, capsys):
    uid, other = _user(client, "going@example.test"), _user(client, "staying@example.test")
    meeting_api.refuse = 502
    r = _delete(client, uid)
    assert r.status_code == 502 and f"/admin/users/{uid}/deletion" in r.json()["detail"]
    stamp = client.get(f"/admin/users/{uid}", headers=_admin()).json()["data"]["deletion"]
    assert stamp["attempts"] == 1 and "down" in stamp["last_error"]

    assert _retry(client, after=timedelta(0)) == 0, "not before its turn"
    capsys.readouterr()
    assert _retry(client) == 1 and _exists(client, uid)
    assert '"event":"account_delete_failed"' in capsys.readouterr().out
    after = client.get(f"/admin/users/{uid}", headers=_admin()).json()["data"]["deletion"]
    assert after["attempts"] == 2 and after["requested_at"] == stamp["requested_at"]

    meeting_api.refuse = None
    assert _retry(client, after=timedelta(seconds=2 * deletion.RETRY_AFTER_S + 2)) == 1
    assert not _exists(client, uid) and _exists(client, other)
    assert _sql(client, "SELECT count(*) FROM meetings WHERE user_id = :u", u=uid) == [(0,)]
    assert _sql(client, "SELECT count(*) FROM meetings WHERE user_id = :u", u=other) == [(1,)]
    assert set(meeting_api.asked) == {uid}, "nobody else's files are ever asked for"
    assert _retry(client) == 0


def test_one_deletion_that_keeps_failing_does_not_hold_up_another(client, meeting_api):
    first, second = _user(client, "first@example.test"), _user(client, "second@example.test")
    meeting_api.refuse = 502
    assert (_delete(client, first).status_code, _delete(client, second).status_code) == (502, 502)
    meeting_api.asked.clear()
    assert _retry(client) == 2
    assert meeting_api.asked == [first, second]


def test_a_deletion_that_breaks_does_not_hold_up_the_ones_after_it(client, meeting_api):
    first, second = _user(client, "breaks@example.test"), _user(client, "waits@example.test")
    meeting_api.refuse = 502
    _delete(client, first), _delete(client, second)
    meeting_api.refuse, meeting_api.broken = None, {first}
    assert _retry(client) == 2
    assert _exists(client, first) and not _exists(client, second)


def test_the_account_is_closed_while_its_deletion_is_pending(client, meeting_api):
    uid = _user(client, "closed@example.test")
    key = client.post(f"/admin/users/{uid}/tokens?scopes=bot,tx", headers=_admin()).json()
    _sql(client, "UPDATE users SET data = data || '{\"calendar_ics_url\": \"https://cal.example.test/a.ics\"}' "
                 "WHERE id = :u", u=uid)

    def doors():
        session = client.post("/internal/sessions", json={"user_id": uid},
                              headers={**INTERNAL, "X-Terminal-Session-Secret": "terminal"})
        return {
            "key": client.post("/internal/validate", headers=INTERNAL, json={"token": key["token"]}).status_code,
            "own routes": client.get("/user/calendar", headers={"X-API-Key": key["token"]}).status_code,
            "session": session.status_code,
            "bot context": client.get(f"/internal/users/{uid}/bot-context", headers=INTERNAL).status_code,
            "key state": client.get(f"/internal/users/{uid}/api-keys/{key['id']}", headers=INTERNAL).json()["active"],
            "calendars": len(client.get("/internal/calendar-configs", headers=INTERNAL).json()["configs"]),
        }

    open_ = {"key": 200, "own routes": 200, "session": 201, "bot context": 200, "key state": True, "calendars": 1}
    assert doors() == open_
    meeting_api.refuse = 409
    assert _delete(client, uid).status_code == 409
    assert doors() == {"key": 401, "own routes": 403, "session": 403, "bot context": 404, "key state": False,
                       "calendars": 0}

    r = client.delete(f"/admin/users/{uid}/deletion", headers=_admin())
    assert r.status_code == 200 and "deletion" not in r.json()["data"]
    assert doors() == open_
    meeting_api.asked.clear()
    assert _retry(client) == 0 and meeting_api.asked == [], "a withdrawn request is never tried again"
    assert client.delete(f"/admin/users/{uid}/deletion", headers=_admin()).status_code == 404
    assert client.delete(f"/admin/users/{uid}/deletion").status_code in (401, 403)


def test_a_withdrawal_during_an_attempt_keeps_the_account(client, meeting_api):
    uid = _user(client, "changed-mind@example.test")
    meeting_api.during = lambda _uid: _sql(client, "UPDATE users SET data = data - 'deletion' WHERE id = :u", u=uid)
    r = _delete(client, uid)
    assert r.status_code == 409 and "withdrawn" in r.json()["detail"] and "tried again" not in r.json()["detail"]
    assert _exists(client, uid) and _retry(client) == 0


def test_a_request_made_again_during_an_attempt_is_another_request(client, meeting_api):
    uid = _user(client, "asked-again@example.test")
    meeting_api.during = lambda _uid: _sql(
        client, "UPDATE users SET data = jsonb_set(data, '{deletion,requested_at}', '\"another\"') WHERE id = :u", u=uid)
    assert _delete(client, uid).status_code == 409
    assert _exists(client, uid)


def test_two_attempts_at_once_end_in_one_deletion(client, meeting_api):
    uid = _user(client, "twice@example.test")
    meeting_api.during = lambda _uid: _sql(client, "DELETE FROM users WHERE id = :u", u=uid)
    assert _delete(client, uid).status_code == 204


def test_a_stamp_left_by_a_process_that_died_is_taken_up(client, meeting_api):
    uid = _user(client, "crashed@example.test")
    _sql(client, "UPDATE users SET data = '{\"deletion\": {\"requested_at\": \"2026-01-01T00:00:00.000000Z\", "
                 "\"attempts\": 1, \"last_attempt_at\": \"2026-01-01T00:00:00.000000Z\"}}' WHERE id = :u", u=uid)
    assert _retry(client, after=timedelta(0)) == 1
    assert not _exists(client, uid)


def _registry(client, method, path, body=None):
    r = client.request(method, f"/internal/registry{path}", headers=INTERNAL, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _invite(name, by, emails=None):
    return {"id": name, "hash": f"hash-{name}", "role": "viewer", "mode": "restricted" if emails else "open",
            "expires_at": 4102444800, "created_by": str(by), **({"allowed_emails": emails} if emails else {})}


def test_the_persons_places_and_invitations_go_and_the_workspace_stays(client):
    uid, other = _user(client, "Going@example.test"), _user(client, "staying@example.test")
    both = [{"subject": str(uid), "role": "owner", "email": "going@example.test"}, {"subject": str(other), "role": "owner", "added_by": str(uid)}]
    _registry(client, "PUT", "/workspaces/team", {"members": both})
    _registry(client, "PUT", "/workspaces/alone", {"members": both[:1]})
    _registry(client, "PUT", "/rooms/r1/members", {"members": [{"subject": str(uid), "role": "member"},
                                                             {"subject": str(other), "role": "owner"}]})
    _registry(client, "PUT", "/workspaces/team/invites", {"invites": [
        _invite("sent", uid), _invite("only-them", other, ["GOING@example.test"]),
        _invite("two", other, ["going@example.test", "c@example.test"]),
        _invite("longer", other, ["not-going@example.test"]), _invite("open", other)]})
    paid = client.post("/internal/principals/workspace", headers=INTERNAL, json={"workspace_id": "team", "bills_to": uid})
    assert paid.status_code == 200, paid.text

    assert _delete(client, uid).status_code == 204
    team = _registry(client, "GET", "/workspaces/team")
    assert team["members"][0].get("added_by") is None
    assert [m["subject"] for m in team["members"]] == [str(other)] and team["workspace"]["owner"] == str(other)
    alone = _registry(client, "GET", "/workspaces/alone")
    assert alone["members"] == [] and alone["workspace"]["owner"] is None
    assert [m["subject"] for m in _registry(client, "GET", "/rooms/r1/members")["members"]] == [str(other)]
    left = {i["id"]: i.get("allowed_emails") for i in _registry(client, "GET", "/workspaces/team/invites")["invites"]}
    assert left == {"two": ["c@example.test"], "longer": ["not-going@example.test"], "open": None}
    assert _sql(client, "SELECT bills_to FROM principals WHERE workspace_id = 'team'") == [(None,)]
