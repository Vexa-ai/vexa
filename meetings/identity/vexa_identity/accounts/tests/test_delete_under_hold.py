"""Deleting an account while a legal hold covers it, or a meeting of it."""
import pytest

from vexa_identity.accounts import erasure as account_erase

from conftest import requires_docker
from test_admin_user_delete import _sql, _user, client  # noqa: F401 — client is a fixture
from test_stack_admin_api import _admin

pytestmark = requires_docker


@pytest.fixture()
def erased(monkeypatch):
    """The accounts whose meetings the Meeting API was asked to erase."""
    asked = []

    async def erase(user_id, *a, **k):
        asked.append(user_id)

    monkeypatch.setattr(account_erase, "erase_meetings", erase)
    return asked


def _held(client, scope, target):
    _sql(client, "INSERT INTO legal_holds (scope, target, reason, placed_by, placed_as) "
                 "VALUES (:s, :t, 'case', 1, 'operator')", s=scope, t=str(target))


def _meeting(client, uid):
    return _sql(client, "INSERT INTO meetings (user_id, platform, status, data) VALUES (:u, 'zoom', 'completed', "
                        "'{\"workspace_id\": \"w1\"}') RETURNING id", u=uid)[0][0]


@pytest.mark.parametrize("scope", ["meeting", "account", "workspace"])
def test_a_hold_refuses_before_anything_is_deleted(client, erased, scope):  # noqa: F811
    uid = _user(client, f"{scope}@hold.test")
    mid = _meeting(client, uid)
    _held(client, scope, {"meeting": mid, "account": uid, "workspace": "w1"}[scope])
    r = client.delete(f"/admin/users/{uid}", headers=_admin())
    assert r.status_code == 409 and "legal hold" in r.json()["detail"]
    assert erased == []
    assert client.get(f"/admin/users/{uid}", headers=_admin()).status_code == 200
    _sql(client, "UPDATE legal_holds SET lifted_at = now()")
    assert client.delete(f"/admin/users/{uid}", headers=_admin()).status_code == 204


def test_a_hold_on_an_account_without_meetings_refuses(client, erased):  # noqa: F811
    uid = _user(client, "empty@hold.test")
    _held(client, "account", uid)
    assert client.delete(f"/admin/users/{uid}", headers=_admin()).status_code == 409


def test_a_hold_placed_while_the_meetings_were_erased_keeps_the_rows(client, monkeypatch):  # noqa: F811
    uid = _user(client, "race@hold.test")
    mid = _meeting(client, uid)

    async def erase(user_id, *a, **k):
        _held(client, "account", uid)

    monkeypatch.setattr(account_erase, "erase_meetings", erase)
    assert client.delete(f"/admin/users/{uid}", headers=_admin()).status_code == 409
    assert _sql(client, "SELECT id FROM meetings") == [(mid,)]


def test_holds_that_cannot_be_read_refuse(client, erased):  # noqa: F811
    uid = _user(client, "unreadable@hold.test")
    _sql(client, "DROP TABLE legal_holds CASCADE")
    assert client.delete(f"/admin/users/{uid}", headers=_admin()).status_code == 503
    assert erased == []
