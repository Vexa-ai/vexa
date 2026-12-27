"""A provider whose customers each have an address of their own (connect/own_app.py, `org`): the address is the record's, held to the
endings of the reviewed list; a refused token is renewed once; a sign-in nobody uses is renewed by the follower."""
from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from test_own_keys import ME, service, world  # noqa: F401
from test_own_oauth import REDIRECT, _callback, _connect, _view
from vexa_broker.connect import own_app as oo

ORG, SANDBOX = "acme.crm.example.com", "acme--trial.sandbox.crm.example.com"
WEEK = 7 * 86400
#: an invented service: the list that ships names none with such addresses, a newer list brings one
ENTRY = {"title": "Example CRM", "org": {"ends": [".crm.example.com", ".sandbox.crm.example.com"]},
         **{k: "https://{org}/oauth2/" + k for k in ("authorize", "token", "revoke")}, "host": "{org}", "scopes": ["api", "refresh_token"], "params": {},
         "lifetime": 900, "renew_every": WEEK,
         "calls": {"query": {"method": "GET", "path": "/api/records", "reads": "records that a question names", "args": {"q": {"type": "string", "max": 4000}}}}}


class Crm:
    def __init__(self, s):
        self.asked, self.good, self.n, s.answer = [], None, 0, self.answer

    def answer(self, r: httpx.Request):
        host, form = r.headers["host"], {k: v[0] for k, v in parse_qs(r.content.decode()).items()}
        self.asked.append((host, r.url.path, form.get("grant_type"), form.get("refresh_token")))
        if r.url.path == "/oauth2/token":              # no expires_in, and a new refresh token each time
            self.n += 1
            self.good = "made-up-access-%d" % self.n
            return httpx.Response(200, json={"access_token": self.good, "refresh_token": "made-up-refresh-%d" % self.n, "token_type": "Bearer", "scope": "api refresh_token"})
        if r.url.path == "/api/records":
            return httpx.Response(200, json={"records": []}) if r.headers["authorization"] == "Bearer " + self.good else httpx.Response(401)
        return httpx.Response(200)


@pytest.fixture
def crm(world, service, monkeypatch):  # noqa: F811
    monkeypatch.setattr(oo, "PROVIDERS", oo.PROVIDERS)      # put back after the test
    oo.providers_of({"contract": "own_oauth_providers.v1", "providers": {**oo.PROVIDERS, "example-crm": {**ENTRY}}})()
    world.own_keys.oauth._redirect = REDIRECT
    return Crm(service)


def _record(org=ORG, **more):
    return {"kind": "OAuthConnection", "provider": "example-crm", "why": "So your calls are in your CRM.", "org": org, **more}


def _signed_in(world, org=ORG):  # noqa: F811
    rid = world.core_.put(_record(org))
    url = _connect(world, rid, client="made-up-client").json()["authorize_url"]
    assert urlsplit(url).hostname == org
    assert _callback(world, parse_qs(urlsplit(url).query)["state"][0]).json()["status"] == "connected"
    return rid


def _query(world, rid):  # noqa: F811
    d = world.broker_.store.get("own-" + rid).data
    return world.own_keys.oauth.use({"record": rid, "call": "query", "args": {"q": "SELECT Id FROM Account"}, "as": ME}, d)


@pytest.mark.parametrize("org", [ORG, SANDBOX])
def test_everything_goes_to_the_customers_own_address(world, crm, org):  # noqa: F811
    rid = _signed_in(world, org)
    assert _view(world, rid).json()["host"] == org
    assert _query(world, rid) == {"status": "ok", "answer": {"records": []}}
    assert {h for h, *_ in crm.asked} == {org}


@pytest.mark.parametrize("org", ["evil.example.com", "crm.example.com", ".crm.example.com", "a.b.crm.example.com", "acme.crm.example.com.evil.example",
                                 "acme.crm.example.com/x", "ACME.crm.example.com", "x@acme.crm.example.com", "", None, 7])
def test_an_address_that_is_not_the_providers_is_refused(world, crm, org):  # noqa: F811
    assert _view(world, world.core_.put(_record(org))).json()["reason"] == "unknown_provider"
    assert crm.asked == []


def test_an_address_is_given_only_where_the_list_asks_for_one(crm):
    assert oo.fits({"provider": "gmail", "why": "x", "org": ORG}) == "unknown_provider"
    assert oo.fits({"provider": "example-crm", "why": "x"}) == "unknown_provider"


def test_a_refused_token_is_renewed_once(world, crm):  # noqa: F811
    rid = _signed_in(world)
    crm.good = "ended at the provider"
    assert _query(world, rid)["status"] == "ok"
    assert [a[2:] for a in crm.asked if a[2]] == [("authorization_code", None), ("refresh_token", "made-up-refresh-1")]


def test_a_quiet_sign_in_is_renewed_and_its_new_token_kept(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    start = keys.clock()
    keys.tick()
    assert crm.n == 1
    for week in (1, 2):
        keys.clock = lambda week=week: start + week * WEEK + 60
        keys.tick()
        keys.tick()
        assert crm.n == 1 + week
        assert world.broker_.store.get("own-" + rid).data["tokens"]["refresh_token"] == "made-up-refresh-%d" % (1 + week)
    assert crm.asked[-1][3] == "made-up-refresh-2"


@pytest.mark.parametrize("change", [{"org": {"ends": [".com"]}}, {"org": {"ends": []}}, {"host": "login.crm.example.com"}, {"token": "https://evil.example/{org}"}, {"lifetime": 1}])
def test_a_list_with_a_loose_address_does_not_load(change):
    with pytest.raises(ValueError):
        oo.read({"contract": "own_oauth_providers.v1", "providers": {"x": {**ENTRY, **change}}})
