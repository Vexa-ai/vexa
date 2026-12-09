"""/internal/validate answers a `brain-connect` key as a plain person, whoever its person is.

Founder, 9 Dec 2026: an admin connects too (`POST /connect`, app/connect.py). The key made there never
carries an admin's reach: whatever `users.data.is_admin`, `VEXA_ADMIN_EMAILS` or the admin-account stamp
say, the key validates with is_admin False and admin_account False, scopes bot and tx. The person's other
keys are unchanged. The gateway asks this check on every request (no cache).
"""
from __future__ import annotations

import json

from sqlalchemy import create_engine, text

from admin_api.app import admin_account
from admin_api.app import connect as connect_mod

from conftest import requires_docker
from test_connect import EMAIL, _admin, client, connect, counter, id_token  # noqa: F401 — fixtures
from test_stack_admin_api import INTERNAL_SECRET

pytestmark = requires_docker


def _exec(pg_url, sql, **params):
    engine = create_engine(pg_url)
    try:
        with engine.begin() as conn:
            conn.execute(text(sql), params)
    finally:
        engine.dispose()


def _validate(client, key):
    return client.post("/internal/validate", headers={"X-Internal-Secret": INTERNAL_SECRET}, json={"token": key})


def _connected(client):
    r = connect(client)
    assert r.status_code == 200, r.text
    return r.json()["user_id"], r.json()["key"]


def _other_key(client, uid, name="my laptop"):
    r = client.post(f"/admin/users/{uid}/tokens", headers=_admin(), json={"scopes": ["bot", "tx"], "name": name})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def test_a_non_admins_brain_connect_key_validates_as_before(client):
    uid, key = _connected(client)
    v = _validate(client, key)
    assert v.status_code == 200 and v.json()["user_id"] == uid and v.json()["is_admin"] is False


def _is_plain(v):
    return v.status_code == 200 and v.json()["is_admin"] is False and v.json()["admin_account"] is False


def test_the_admin_role_leaves_the_brain_connect_key_plain(client, pg_url):
    uid, key = _connected(client)
    other = _other_key(client, uid)
    _exec(pg_url, "UPDATE users SET data = data || '{\"is_admin\": true}'::jsonb WHERE id = :u", u=uid)
    assert _is_plain(_validate(client, key))
    v = _validate(client, other)
    assert v.status_code == 200 and v.json()["is_admin"] is True, "the admin's other keys are unchanged"


def test_an_admin_named_by_the_deployment_has_a_plain_brain_connect_key(client, monkeypatch):
    uid, key = _connected(client)
    other = _other_key(client, uid)
    monkeypatch.setenv("VEXA_ADMIN_EMAILS", EMAIL)
    assert _is_plain(_validate(client, key))
    assert _validate(client, other).json()["is_admin"] is True


def test_the_admin_account_stamp_leaves_the_brain_connect_key_plain(client, pg_url):
    uid, key = _connected(client)
    stamp = json.dumps({admin_account.ACCOUNT_FIELD: admin_account.ACCOUNT_ADMIN})
    _exec(pg_url, "UPDATE users SET data = data || CAST(:s AS jsonb) WHERE id = :u", s=stamp, u=uid)
    assert _is_plain(_validate(client, key))


def test_a_key_a_person_names_brain_connect_themselves_is_plain_too(client, pg_url):
    admin = client.post("/admin/users", headers=_admin(), json={"email": "cy@corp.example"}).json()["id"]
    _exec(pg_url, "UPDATE users SET data = data || '{\"is_admin\": true}'::jsonb WHERE id = :u", u=admin)
    assert _is_plain(_validate(client, _other_key(client, admin, name=connect_mod.KEY_NAME)))
    assert _validate(client, _other_key(client, admin, name="Brain-Connect")).json()["is_admin"] is True, \
        "the exact name only"
