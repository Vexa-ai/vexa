"""An operator's temporary raise of one account's bot cap (bot_limits/raise_.py): the pure rule, then the routes.
It only raises, it ends by itself, it never lifts a blocked or the admin account, it needs the admin credential,
it is invisible for a pay-as-you-go account while the switch is off, and no route a person's own token reaches can set one."""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from vexa_identity.signin import admin_account as aa
from vexa_identity.bot_limits import raise_ as bl
from conftest import requires_docker
from test_admin_account import ADMIN, PERSON, _h, _mk, _token, _who, client  # noqa: F401  (fixture reuse)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def _iso(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _data(top, until):
    return {"bot_limits": {"raise": {"max": top, "until": until, "set_by": "t", "reason": "t"}}}


# ── the pure rule ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("own,data,expect", [
    (5, {}, 5),
    (5, _data(12, "2026-12-19T00:00:00Z"), 12),                     # live raise above
    (5, _data(3, "2026-12-19T00:00:00Z"), 5),                      # a raise never lowers
    (5, _data(12, "2026-12-18T11:00:00Z"), 5),                     # ended: by itself
    (5, _data(12, "2026-12-19T00:00:00"), 5),                      # no time zone: not read
    (5, _data(True, "2026-12-19T00:00:00Z"), 5),                   # not a whole number
    (0, _data(12, "2026-12-19T00:00:00Z"), 0),                     # a blocked account stays blocked
    (None, _data(12, "2026-12-19T00:00:00Z"), 0),
    (5, "not an object", 5),
    (5, _data(9000, "2026-12-19T00:00:00Z"), 500),                 # read-time bound: at most 500
    (5, _data(12, "2027-06-01T00:00:00Z"), 5),                     # read-time bound: past 90 days, not read
])
def test_effective_cap(own, data, expect):
    assert bl.effective_cap(own, data, NOW) == expect


def test_request_bounds():
    ok = dict(max_concurrent_bots=9, until=_iso(7), set_by="ops", reason="why")
    bl.RaiseRequest(**ok)
    for bad in [dict(max_concurrent_bots=0), dict(max_concurrent_bots=501), dict(max_concurrent_bots="9"),
                dict(until=_iso(-1)), dict(until=_iso(91)), dict(until="2026-12-30T00:00:00"),
                dict(set_by=""), dict(reason=""), dict(extra="x")]:
        with pytest.raises(ValidationError):
            bl.RaiseRequest(**{**ok, **bad})


def test_without_raise_keeps_every_other_key():
    data = {"x": 1, "bot_limits": {"raise": {"max": 9}, "other": 2}}
    assert bl.without_raise(data) == {"x": 1, "bot_limits": {"other": 2}}
    assert bl.without_raise({"x": 1, "bot_limits": {"raise": {}}}) == {"x": 1}


# ── the routes ────────────────────────────────────────────────────────────────────────────────
def _admin():
    from test_stack_admin_api import _admin as a
    return a()


def _caps(client, uid):
    who = _who(client, _token(client, uid))
    ctx = client.get(f"/internal/users/{uid}/bot-context", headers=_h()).json()
    return who["max_concurrent"], ctx["max_concurrent"]


def _raise(client, uid, top, days=7, headers=None):
    return client.put(f"/admin/users/{uid}/bot-limits/raise", headers=_admin() if headers is None else headers,
                      json={"max_concurrent_bots": top, "until": _iso(days), "set_by": "test", "reason": "test"})


@requires_docker
def test_raise_lifts_the_cap_and_clear_ends_it(client):
    uid = _mk(client, PERSON)
    own = _caps(client, uid)[0]
    assert _raise(client, uid, own + 4).status_code == 200
    assert _caps(client, uid) == (own + 4, own + 4)
    assert client.delete(f"/admin/users/{uid}/bot-limits/raise", headers=_admin()).status_code == 200
    assert _caps(client, uid) == (own, own)


@requires_docker
def test_switch_off_lifts_pay_as_you_go_and_keeps_the_raise_for_others(client, monkeypatch):
    from test_stack_admin_api import _admin
    uid = _mk(client, PERSON)
    own = _caps(client, uid)[0]
    assert _raise(client, uid, own + 4).status_code == 200
    monkeypatch.setenv("VEXA_BOT_LIMITS", "off")
    assert _caps(client, uid) == (own + 4, own + 4)                       # no tier: capped, raise held
    r = client.patch(f"/admin/users/{uid}", json={"data": {"subscription_tier": "bot_service"}}, headers=_admin())
    assert r.status_code == 200, r.text
    assert _caps(client, uid) == (None, None)                             # pay-as-you-go: no cap


@requires_docker
def test_refusals(client, monkeypatch):
    uid = _mk(client, PERSON)
    own = _caps(client, uid)[0]
    assert _raise(client, uid, own).status_code == 422                     # not above its own cap
    assert _raise(client, uid, own + 1, headers={}).status_code in (401, 403)  # no admin credential
    tok = _token(client, uid)
    assert _raise(client, uid, own + 1, headers={"X-API-Key": tok}).status_code in (401, 403)
    assert client.patch(f"/admin/users/{uid}", headers=_admin(), json={"max_concurrent_bots": 0}).status_code == 200
    assert _raise(client, uid, 9).status_code == 409                       # a blocked account
    monkeypatch.setenv(aa.ENV_KEY, ADMIN)
    aid = _mk(client, ADMIN)
    assert _raise(client, aid, 9).status_code == 409                       # the admin account
    assert _caps(client, aid) == (0, 0)


@requires_docker
def test_a_person_cannot_set_a_raise_through_their_own_routes(client):
    uid = _mk(client, PERSON)
    own = _caps(client, uid)[0]
    tok = _token(client, uid)
    smuggled = {"bot_limits": {"raise": {"max": 400, "until": _iso(7), "set_by": "me", "reason": "me"}}}
    for method, path in (("put", "/user/webhook"), ("put", "/user/models"), ("put", "/user/transcription"),
                         ("put", "/user/calendar"), ("post", "/user/calendars")):
        r = getattr(client, method)(path, headers={"X-API-Key": tok}, json=smuggled)
        assert r.status_code in (200, 201, 422), (path, r.status_code)
        assert _caps(client, uid) == (own, own), path
    r = client.patch(f"/admin/users/{uid}", headers=_admin(), json={"data": smuggled})
    assert r.status_code == 422, r.status_code          # the admin PATCH's data model has no bot_limits
    assert _caps(client, uid) == (own, own)


@requires_docker
def test_the_person_never_reads_the_operators_raise(client):
    uid = _mk(client, PERSON)
    own = _caps(client, uid)[0]
    assert _raise(client, uid, own + 4).status_code == 200
    tok = _token(client, uid)
    r = client.put("/user/webhook", headers={"X-API-Key": tok}, json={"webhook_url": "https://example.com/vexa-hook"})
    assert r.status_code == 200, r.text
    assert "bot_limits" not in (r.json().get("data") or {})
    read = client.get(f"/admin/users/{uid}", headers=_admin()).json()
    assert read["data"]["bot_limits"]["raise"]["set_by"] == "test"    # the operator still reads it
