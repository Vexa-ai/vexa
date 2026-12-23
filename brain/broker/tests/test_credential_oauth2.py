"""broker.v1 `credential.oauth2` (calendar as data, slice R1): a Connection may declare how a person's OAuth grant is made, next to
`credential.provider`. `connections.fits` and the sealed broker.v1 schema shape-check the block strictly; nothing else reads it yet.
A made-up service, "acme-cal", with its own made-up endpoints."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from conftest import with_acme
from credential_broker import connections as cx

SCHEMA = Path(__file__).resolve().parents[2] / "shared" / "contracts" / "broker.v1" / "broker.schema.json"

OAUTH2 = {
    "client": "acme",
    "authorize": "https://login.acme-cal.test/oauth/authorize",
    "token": "https://login.acme-cal.test/oauth/token",
    "scopes": ["https://acme-cal.test/scope/items.read", "items.list"],
    "params": {"access_type": "offline", "prompt": "consent"},
    "account": {"call": "me.get", "at": "owner.id"},
}
BODY = {
    "kind": "Connection",
    "name": "acme-cal",
    "host": "api.acme-cal.test",
    "auth": "person",
    "credential": {"provider": "acme_cal", "oauth2": OAUTH2},
    "grant_days": 365,
    "calls": {
        "items.list": {"method": "GET", "path": "/v1/items", "args": ["since"], "money": False},
        "items.one": {"method": "GET", "path": "/v1/items/{id}", "args": ["id"], "money": False},
        "items.add": {"method": "POST", "path": "/v1/items", "args": ["title"], "money": False},
        "me.get": {"method": "GET", "path": "/v1/me", "money": False, "keep": ["owner.id"]},
    },
}


def _schema():
    full = with_acme(json.loads(SCHEMA.read_text()))
    return Draft202012Validator(dict(full, **{"$ref": "#/$defs/connection"}))


def body(**oauth2):
    b = copy.deepcopy(BODY)
    for k, v in oauth2.items():
        if v is DROP:
            b["credential"]["oauth2"].pop(k)
        else:
            b["credential"]["oauth2"][k] = v
    return b


DROP = object()


def test_a_connection_with_an_oauth2_block_fits():
    assert cx.fits(BODY) == ""
    assert not list(_schema().iter_errors(BODY))


def test_params_may_be_left_out():
    b = body(params=DROP)
    assert cx.fits(b) == "" and not list(_schema().iter_errors(b))


def test_todays_credential_with_no_oauth2_block_still_fits():
    b = copy.deepcopy(BODY)
    del b["credential"]["oauth2"]
    assert cx.fits(b) == "" and not list(_schema().iter_errors(b))


def test_no_other_key_next_to_provider():
    b = copy.deepcopy(BODY)
    b["credential"]["scopes"] = ["x"]
    assert cx.fits(b) == "credential" and list(_schema().iter_errors(b))


def test_oauth2_needs_a_provider():
    b = copy.deepcopy(BODY)
    del b["credential"]["provider"]
    assert cx.fits(b) == "credential" and list(_schema().iter_errors(b))


HTTPS_BAD = ["http://login.acme-cal.test/oauth/token", "https://login.acme-cal.test:8443/oauth/token",
             "https://login.acme-cal.test/oauth/token?x=1", "https://login.acme-cal.test/oauth/token#x",
             "https://user:pw@login.acme-cal.test/oauth/token", "https://127.0.0.1/oauth/token", "https://localhost/oauth/token",
             "https://login.acme-cal.test/a b", "login.acme-cal.test/oauth/token", "", 7, None, ["https://login.acme-cal.test/"],
             "https://" + "a" * 600 + ".test/"]

# (what changes, the fixed word fits answers, whether the schema refuses it too: a call of this Connection, made with no
# arguments, is the broker's own check, beyond what a JSON schema says)
REFUSED = [
    ({"client": DROP}, "oauth2 fields", True),
    ({"scopes": DROP}, "oauth2 fields", True),
    ({"account": DROP}, "oauth2 fields", True),
    ({"authorize": DROP}, "oauth2 fields", True),
    ({"token": DROP}, "oauth2 fields", True),
    ({"redirect": "https://login.acme-cal.test/cb"}, "oauth2 fields", True),
    ({"client": "Acme"}, "oauth2 client", True),
    ({"client": ""}, "oauth2 client", True),
    ({"client": "a" * 33}, "oauth2 client", True),
    ({"client": "acme-cal"}, "oauth2 client", True),
    ({"client": 3}, "oauth2 client", True),
    *[({"authorize": v}, "oauth2 authorize", True) for v in HTTPS_BAD],
    *[({"token": v}, "oauth2 token", True) for v in HTTPS_BAD],
    ({"scopes": []}, "oauth2 scopes", True),
    ({"scopes": "items.list"}, "oauth2 scopes", True),
    ({"scopes": ["items.list", "items.list"]}, "oauth2 scopes", True),
    ({"scopes": ["items list"]}, "oauth2 scopes", True),
    ({"scopes": [3]}, "oauth2 scopes", True),
    ({"scopes": [{"a": 1}]}, "oauth2 scopes", True),
    ({"scopes": ["s%d" % i for i in range(33)]}, "oauth2 scopes", True),
    ({"params": []}, "oauth2 params", True),
    ({"params": {"access_type": 1}}, "oauth2 params", True),
    ({"params": {"redirect_uri": "https://evil.test/cb"}}, "oauth2 params", True),
    ({"params": {"scope": "everything"}}, "oauth2 params", True),
    ({"params": {"client_id": "other"}}, "oauth2 params", True),
    ({"params": {"state": "x"}}, "oauth2 params", True),
    ({"params": {"code_challenge_method": "plain"}}, "oauth2 params", True),
    ({"params": {"response_type": "token"}}, "oauth2 params", True),
    ({"params": {"cookie": "x"}}, "oauth2 params", True),
    ({"params": {"bad key": "x"}}, "oauth2 params", True),
    ({"params": {"p%d" % i: "x" for i in range(17)}}, "oauth2 params", True),
    ({"params": {"prompt": "x" * 201}}, "oauth2 params", True),
    ({"account": "me.get"}, "oauth2 account", True),
    ({"account": {"call": "me.get"}}, "oauth2 account", True),
    ({"account": {"call": "me.get", "at": "owner.id", "take": {}}}, "oauth2 account", True),
    ({"account": {"call": "me.get", "at": "owner..id"}}, "oauth2 account", True),
    ({"account": {"call": "me.get", "at": ""}}, "oauth2 account", True),
    ({"account": {"call": "nobody.get", "at": "owner.id"}}, "oauth2 account", False),
    ({"account": {"call": "items.one", "at": "id"}}, "oauth2 account", False),
    ({"account": {"call": "items.add", "at": "id"}}, "oauth2 account", False),
    ({"account": {"call": "messages.send", "at": "id"}}, "oauth2 account", True),
]


@pytest.mark.parametrize("change,why,schema_too", REFUSED, ids=[str(i) for i in range(len(REFUSED))])
def test_each_bad_oauth2_block_is_refused_with_its_fixed_word(change, why, schema_too):
    b = body(**change)
    assert cx.fits(b) == why
    assert bool(list(_schema().iter_errors(b))) == schema_too


def test_the_oauth2_block_never_comes_without_auth_person():
    b = copy.deepcopy(BODY)
    b["auth"] = "service"
    assert cx.fits(b) == "credential"

