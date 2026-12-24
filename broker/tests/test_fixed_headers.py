"""Fixed version headers: one shape for a declared service Connection and a person's own KeyConnection,
at most two, values fixed in the declaration, never the key's header, a credential, a cookie or a reroute; the call sends them
beside the key, and the key always wins its own header."""
from __future__ import annotations

import pytest

from vexa_broker.connections import catalog as cx
from vexa_broker.calls import declared_call
from vexa_broker.connect import own_key as own_keys

BASE = {"kind": "Connection", "name": "calcom", "host": "api.cal.com", "auth": "service",
        "calls": {"bookings.list": {"method": "GET", "path": "/v2/bookings", "args": ["skip"], "money": False}}}


def body(**kw):
    return {**BASE, **kw}


def test_a_service_connection_may_carry_a_version_header():
    assert cx.fits(body(headers={"cal-api-version": "2024-08-13"})) == ""
    assert cx.fits(body(headers={"cal-api-version": "2024-08-13", "Stripe-Version": "2024-06-20"})) == ""


@pytest.mark.parametrize("headers", [
    {"Authorization": "x"}, {"X-Api-Key": "abc"}, {"auth-version": "1"}, {"token-version": "1"}, {"cookie-version": "1"},
    {"session-version": "1"}, {"proxy-version": "1"}, {"x-proxy-version": "1"}, {"x-forwarded-version": "1"}, {"override-version": "1"},
    {"Host": "x"}, {"Content-Version": "1"}, {"accept": "json"}, {"a-version": "1", "b-version": "2", "c-version": "3"},
    {"cal-api-version": "1", "CAL-API-VERSION": "2"}, {"cal-api-version": "a b"}, {"cal-api-version": ""}, {"cal-api-version": 1},
    [], "cal-api-version"])
def test_anything_else_is_refused(headers):
    assert cx.fits(body(headers=headers)) == "headers"


def test_only_a_service_connection_carries_them():
    assert cx.fits(body(auth="none", headers={"cal-api-version": "1"})) == "headers"


def test_never_the_name_of_the_keys_own_header():
    assert cx.fixed_headers_bad({"x-version": "1"}, "X-Version")
    assert not cx.fixed_headers_bad({"x-version": "1"}, "X-Api-Key")


def test_a_key_connection_reads_the_same_rule():
    assert own_keys._versions_bad({"cal-api-version": "2024-08-13"}, None) is False
    assert own_keys._versions_bad({"Authorization": "x"}, None) is True
    assert own_keys._versions_bad({"proxy-version": "1"}, None) is True and own_keys._versions_bad({"x-proxy-version": "1"}, None) is True


def test_the_call_sends_them_and_the_key_keeps_its_header():
    h = {"Accept": "application/json"}
    declared_call._add_key(h, body(headers={"cal-api-version": "2024-08-13"}), "k123")
    assert h["cal-api-version"] == "2024-08-13" and h["Authorization"] == "Bearer k123"
    h = {}
    declared_call._add_key(h, body(), "k123")
    assert set(h) == {"Authorization"}
