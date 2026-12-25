"""`in_person` — recording a room with a phone, switched on by the person who confirmed its text.

Off by default. Its one value names the confirmation text the person agreed to, so a newer text can
ask again. Only the person switches it on, with their own credential: a worker acting for them may
not, and a service on the internal door may only switch it off.

Offline: the DB session is a stub; no Postgres, no docker.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from vexa_identity import delegation
from vexa_identity.app import create_app
from vexa_identity.db import get_db
from vexa_identity.person import settings as ps
from vexa_identity.schema.models import User
from vexa_identity.validation import delegation_revocation as revocation

DLG = "delegation-secret-for-the-in-person-test"
SECRET = "internal-secret-for-the-in-person-test"


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0]

    def scalars(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)


class _Session:
    def __init__(self, users):
        self._users = users

    async def execute(self, stmt):
        ids = [v for v in stmt.compile().params.values() if isinstance(v, int)]
        return _Result([self._users[i] for i in ids if i in self._users])

    def add(self, obj):
        pass

    async def commit(self):
        pass

    async def refresh(self, obj):
        pass


@pytest.fixture()
def people():
    return {47: User(id=47, email="a@example.test", data={})}


@pytest.fixture()
def client(monkeypatch, people):
    monkeypatch.setenv("ADMIN_API_TOKEN", "admin-token-for-the-in-person-test")
    monkeypatch.setenv("VEXA_MCP_DELEGATION_SECRET", DLG)
    monkeypatch.setenv("INTERNAL_API_SECRET", SECRET)

    async def _admitted(jti):
        return True

    monkeypatch.setattr(revocation, "is_admitted", _admitted)
    app = create_app()

    async def _db():
        yield _Session(people)

    app.dependency_overrides[get_db] = _db
    with TestClient(app) as c:
        yield c


def _own_key(client, user):
    from vexa_identity.callers import person_key

    async def _me():
        return user

    for dep in (person_key.get_current_user, person_key.get_current_user_for_update,
                person_key.get_current_person, person_key.get_current_person_for_update):
        client.app.dependency_overrides[dep] = _me
    return {"X-API-Key": "vxa_the-persons-own-key"}


def _worker(regime):
    return {"X-API-Key": delegation.mint_delegation(DLG, subject="47", regime=regime,
                                                     workspaces="*" if regime == "human" else ["47"],
                                                     unit="agent-47-chat-main")}


def test_off_by_default_and_on_only_with_the_named_text():
    assert ps.read({})["in_person"] == ""
    assert ps.apply({}, {"in_person": "in-person.v1"})[ps.DATA_KEY]["in_person"] == "in-person.v1"
    assert ps.apply({}, {"in_person": ""})[ps.DATA_KEY]["in_person"] == ""
    for wrong in ("on", "true", "in-person.v0", "yes"):
        with pytest.raises(ps.Refused):
            ps.apply({}, {"in_person": wrong})


def test_the_person_switches_it_on_and_off_with_their_own_key(client, people):
    h = _own_key(client, people[47])
    assert client.get("/user/settings", headers=h).json()["settings"]["in_person"] == ""
    r = client.put("/user/settings", json={"setting": "in_person", "value": "in-person.v1"}, headers=h)
    assert r.status_code == 200, r.text
    assert people[47].data[ps.DATA_KEY]["in_person"] == "in-person.v1"
    r = client.put("/user/settings", json={"setting": "in_person", "value": ""}, headers=h)
    assert r.status_code == 200, r.text
    assert people[47].data[ps.DATA_KEY]["in_person"] == ""


def test_a_worker_never_switches_it(client, people):
    for regime in ("human", "autonomous"):
        r = client.put("/user/settings", json={"setting": "in_person", "value": "in-person.v1"},
                       headers=_worker(regime))
        assert r.status_code == 403, (regime, r.text)
    assert ps.DATA_KEY not in (people[47].data or {})


def test_a_service_may_switch_it_off_and_never_on(client, people):
    h = {"X-Internal-Secret": SECRET}
    r = client.put("/internal/users/47/settings", json={"in_person": "in-person.v1"}, headers=h)
    assert r.status_code == 403, r.text
    assert ps.DATA_KEY not in (people[47].data or {})
    r = client.put("/internal/users/47/settings", json={"in_person": ""}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["in_person"] == ""
