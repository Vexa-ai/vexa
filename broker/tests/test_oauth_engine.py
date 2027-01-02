"""The OAuth engine from data: a person's grant is made, refreshed and named only from a running
Connection's `credential.oauth2`, held to its client's allow-list (oauth_clients.v1); no catalog, no product in code. A made-up service, "acme-cal",
with its own made-up endpoints; every upstream is a MockTransport or a patch."""
from __future__ import annotations

import copy
import json
import os
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from conftest import ACME, ACME_CLIENT, ACME_OAUTH2, ACME_ALLOW, ACME_PROVIDER, OWNER, nodes
from vexa_broker.connections import catalog as cx
from vexa_broker.calls import declared_call
from vexa_broker.google import providers
from vexa_broker.outside.faults import UpstreamFault
from vexa_broker.connections.grants import Failed
from vexa_broker.google.providers import owner_of as real_owner_of   # before the offline fixture patches it

REPO_CLIENTS = Path(os.environ.get("BROKER_OAUTH_CLIENTS") or Path(__file__).resolve().parents[2] / "deploy" / "oauth-clients.v1.json")   # the deployment's file (BROKER_OAUTH_CLIENTS)
TOKEN = {"access_token": "fixture-user-secret", "refresh_token": "fixture-refresh-secret",
         "expires_at": 99999999999, "scope": " ".join(ACME_OAUTH2["scopes"])}


def _consent(signed, cid):
    r = signed("human", "POST", f"/api/connections/{cid}/authorize", session="browser-session")
    state = parse_qs(urlsplit(r.json()["authorize_url"]).query)["state"][0]
    return "/api/auth/callback?" + urlencode({"state": state, "code": "fixture-code"})


def _row(signed, cid):
    return next(c for c in signed("human", "GET", "/api/connections").json()["connections"] if c["id"] == cid)


class egress:
    """the broker's egress for the exchange: the pinned transport over a MockTransport, the host resolved to `ip`"""

    def __init__(self, wire, ip="93.184.216.34"):
        self.wire, self.ip = wire, ip

    def __enter__(self):
        self.p = [patch.object(declared_call, "TRANSPORT", httpx.MockTransport(self.wire)),
                  patch.object(declared_call, "RESOLVER", lambda host: [self.ip])]
        for x in self.p:
            x.start()

    def __exit__(self, *a):
        for x in self.p:
            x.stop()


def _with(broker, **oauth2):
    body = copy.deepcopy(ACME)
    body["credential"]["oauth2"].update(oauth2)
    broker.nodes = nodes(body)


# ---- the client's allow-list (oauth_clients.v1) ------------------------------------------------------------------------------
@pytest.mark.parametrize("change,why", [
    ({"authorize": "https://evil.test/oauth/authorize"}, "oauth2 authorize not allowed"),
    ({"token": "https://evil.test/oauth/token"}, "oauth2 token not allowed"),
    ({"client": "other"}, "oauth2 client not allowed"),
    ({"scopes": ACME_OAUTH2["scopes"] + ["https://acme-cal.test/scope/everything"]}, "oauth2 scopes over the ceiling"),
    ({"params": {**ACME_OAUTH2["params"], "include_granted_scopes": "true"}}, "oauth2 params not allowed"),
    ({"params": {"access_type": "offline", "prompt": "none"}}, "oauth2 params not allowed"),
])
def test_a_block_outside_its_clients_allow_list_is_refused_in_fixed_words(signed, connection, broker, capsys, change, why):
    cid = connection(ACME_PROVIDER)                                  # set up while the block was within the allow-list
    _with(broker, **change)
    r = signed("human", "POST", f"/api/connections/{cid}/authorize")
    assert r.status_code == 409 and r.json()["detail"] == "This connection is not offered here" and "authorize_url" not in r.text
    assert '"kind":"%s"' % why.replace(" ", "_") in capsys.readouterr().out
    assert signed("agent", "POST", "/api/setup", {"provider": ACME_PROVIDER, "label": "again"}).status_code == 409
    broker.nodes._ok_at = None                                       # started so lately that nothing was read yet: that is no «not offered»
    assert signed("agent", "POST", "/api/setup", {"provider": ACME_PROVIDER, "label": "again"}).status_code == 503


def test_scopes_within_the_ceiling_are_held(signed, connection, broker):
    _with(broker, scopes=ACME_OAUTH2["scopes"][:1])
    q = parse_qs(urlsplit(signed("human", "POST", f"/api/connections/{connection(ACME_PROVIDER)}/authorize")
                          .json()["authorize_url"]).query)
    assert q["scope"] == [ACME_OAUTH2["scopes"][0]]


def test_no_client_allow_list_no_oauth(signed, connection, broker, capsys):
    cid = connection(ACME_PROVIDER)
    object.__setattr__(broker.settings, "oauth_allow", {})
    assert signed("human", "POST", f"/api/connections/{cid}/authorize").status_code == 409
    assert '"kind":"oauth2_client_not_allowed"' in capsys.readouterr().out


def test_a_connection_without_an_oauth2_block_makes_no_grant(signed, broker, capsys):
    """no fallback: a `credential` with no `oauth2` is never set up from anything else"""
    body = copy.deepcopy(ACME)
    del body["credential"]["oauth2"]
    broker.nodes = nodes(body)
    assert signed("agent", "POST", "/api/setup", {"provider": ACME_PROVIDER, "label": "x"}).status_code == 409


def test_two_running_connections_with_one_store_name_make_none(signed, broker):
    other = copy.deepcopy(ACME)
    other["name"] = "acme-cal-2"
    broker.nodes = nodes(ACME, other)
    assert signed("agent", "POST", "/api/setup", {"provider": ACME_PROVIDER, "label": "x"}).status_code == 409


def test_a_connection_whose_host_pin_fails_makes_no_grant(signed, broker, monkeypatch):
    monkeypatch.setattr(cx, "PINS", {k: v for k, v in cx.PINS.items() if not k.startswith("acme-cal")})
    assert signed("agent", "POST", "/api/setup", {"provider": ACME_PROVIDER, "label": "x"}).status_code == 409


def test_the_connections_oauth_answer(acme_pinned):
    c = nodes(ACME)
    allow = {"acme": ACME_ALLOW}
    assert c.oauth(ACME_PROVIDER, allow) == (ACME, "")
    assert c.oauth("nobody", allow) == (None, "no node")
    assert c.oauth(ACME_PROVIDER, {})[1] == "oauth2 client not allowed"


GOOD = {"authorize": ["https://login.acme-cal.test/oauth/authorize"], "exchange": ["https://login.acme-cal.test/oauth/token"],
        "scopes": ["https://acme-cal.test/scope/items.read"], "params": {},
        "connections": {"acme-cal": {"scopes": ["https://acme-cal.test/scope/items.read"], "paths": ["/v1/"]}}}
ONE = GOOD["connections"]["acme-cal"]


@pytest.mark.parametrize("client", [
    {**GOOD, "authorize": ["http://login.acme-cal.test/oauth/authorize"]},
    {**GOOD, "authorize": ["https://login.evil.test/oauth/authorize"]},         # wider than broker.v1's list for the client
    {**GOOD, "exchange": ["https://login.evil.test/oauth/token"]},
    {**GOOD, "scopes": []},
    {**GOOD, "scopes": ["https://evil.test/scope/everything"]},                 # a scope the contract does not let the client name
    {**GOOD, "scopes": ["https://acme-cal.test/scope/mail.send"]},              # never
    {k: v for k, v in GOOD.items() if k != "exchange"},
    {**GOOD, "token": GOOD["exchange"]},                                        # the endpoint is named `exchange`
    {**GOOD, "params": {"scope": ["more"]}},
    {**GOOD, "params": {"x": "offline"}},
    {**GOOD, "params": {"x": []}},
    {**GOOD, "unechoed": [1]},
    {**GOOD, "unechoed": ["offline_access"]},                                   # outside the client's ceiling
    {k: v for k, v in GOOD.items() if k != "connections"},                     # no Connection names: none would run
    {**GOOD, "connections": {}},
    {**GOOD, "connections": {"acme-cal": {**ONE, "scopes": ["https://acme-cal.test/scope/everything"]}}},   # over the client's ceiling
    {**GOOD, "connections": {"acme-cal": {**ONE, "paths": []}}},
    {**GOOD, "connections": {"acme-cal": {**ONE, "paths": ["v1/"]}}},
    {**GOOD, "connections": {"acme-cal": {**ONE, "paths": ["/v1/messages/send/"]}}},                       # a prefix that sends
    {**GOOD, "connections": {"acme-cal": {**ONE, "paths": ["/$batch"]}}},
    {**GOOD, "connections": {"acme-cal": {**ONE, "more": 1}}},
    {**GOOD, "connections": {"Acme Cal": ONE}},
])
def test_a_bad_client_allow_list_stops_the_boot(tmp_path, client):
    f = tmp_path / "clients.json"
    f.write_text(json.dumps({"contract": "oauth_clients.v1", "clients": {"acme": client}}))
    with pytest.raises(ValueError):
        cx.load_oauth_clients(str(f))


def test_a_client_broker_v1_does_not_list_stops_the_boot(tmp_path):
    f = tmp_path / "clients.json"
    f.write_text(json.dumps({"contract": "oauth_clients.v1", "clients": {"other": GOOD}}))
    with pytest.raises(ValueError):
        cx.load_oauth_clients(str(f))
    f.write_text(json.dumps({"contract": "oauth_pins.v1", "pins": {}}))
    with pytest.raises(ValueError):
        cx.load_oauth_clients(str(f))


def test_the_repo_client_file_loads_within_broker_v1():
    if not REPO_CLIENTS.is_file():
        pytest.skip("no oauth_clients.v1 file at %s (set BROKER_OAUTH_CLIENTS)" % REPO_CLIENTS)
    clients = cx.load_oauth_clients(str(REPO_CLIENTS))
    assert set(clients) == {"google"}
    assert not any(s.endswith("gmail.send") or s == "https://mail.google.com/" for s in clients["google"]["scopes"])


# ---- consent, refresh, the owner -----------------------------------------------------------------------------------------------
def test_the_exchange_goes_to_the_blocks_endpoint_with_its_client_and_checks_its_scopes(signed, connection, store):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)
    seen = []

    def wire(r):
        seen.append(("https://" + r.headers["host"] + r.url.path, parse_qs(r.content.decode())))
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "token_type": "Bearer", "expires_in": 3600,
                                         "scope": ACME_OAUTH2["scopes"][0]})               # one scope short
    with egress(wire):
        assert signed("human", "GET", path).json()["status"] == "refused"
    assert seen[0][0] == ACME_OAUTH2["token"]
    assert seen[0][1]["client_id"] == [ACME_CLIENT["client_id"]] and seen[0][1]["client_secret"] == [ACME_CLIENT["client_secret"]]
    assert not store.puts(cid)


def test_a_stored_grant_refreshes_at_the_same_endpoint_with_the_same_client(signed, connection, ready, store, broker):
    """rows made before the engine (same store name) stay refreshable: the pin holds the endpoint and client they were made with"""
    cid = connection(ACME_PROVIDER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "old", "refresh_token": "keep-me", "expires_at": 0, "scope": "x"}})
    seen = []

    def wire(r):
        seen.append(("https://" + r.headers["host"] + r.url.path, parse_qs(r.content.decode())))
        return httpx.Response(200, json={"access_token": "fresh", "token_type": "Bearer", "expires_in": 3600})
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    with egress(wire):
        value = broker.refreshed({"actor": OWNER, "session": "s", "role": "human"}, cid, row,
                                 store.get(cid).data["value"], "op")
    assert value["access_token"] == "fresh" and value["refresh_token"] == "keep-me" and value["scope"] == "x"
    assert seen == [(ACME_OAUTH2["token"], {"client_id": [ACME_CLIENT["client_id"]], "client_secret": [ACME_CLIENT["client_secret"]],
                                             "grant_type": ["refresh_token"], "refresh_token": ["keep-me"]})]


def test_a_refresh_of_a_store_name_no_connection_carries_is_refused(broker, store, stored_row):
    cid = stored_row("retired_name")
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    with pytest.raises(providers.ProviderError):
        broker.refreshed({"actor": OWNER, "session": "s", "role": "human"}, cid, row, {"access_token": "a", "refresh_token": "r",
                                                                                     "expires_at": 0}, "op")


def test_consent_records_the_owner_the_declared_call_names(signed, connection):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)
    with patch.object(providers, "tokens", return_value=TOKEN), \
            patch.object(providers, "owner_of", return_value="me@example.com") as read:
        r = signed("human", "GET", path)
    assert r.json() == {"connection_id": cid, "status": "connected", "provider": ACME_PROVIDER}
    node, o, value, person = read.call_args.args
    assert node["name"] == "acme-cal" and o == ACME_OAUTH2 and value["access_token"] == "fixture-user-secret" and person == OWNER
    row = _row(signed, cid)
    assert row["account"] == "me@example.com" and "fixture-user-secret" not in str(row)


def test_an_owner_the_call_does_not_give_never_blocks_the_connection(signed, connection):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)
    with patch.object(providers, "tokens", return_value=TOKEN), \
            patch.object(providers, "owner_of", side_effect=Failed("provider_unavailable", 30)):
        assert signed("human", "GET", path).json()["status"] == "connected"
    assert _row(signed, cid)["status"] == "ready" and _row(signed, cid)["account"] == ""


def test_a_grant_connected_before_gets_its_owner_on_the_persons_next_list(signed, connection, ready, store):
    cid = connection(ACME_PROVIDER, actor=OWNER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "SECRET", "expires_at": time.time() + 300}})
    with patch.object(providers, "owner_of", return_value="me@example.com") as read:
        assert signed("agent", "GET", "/api/connections").json()["connections"][0]["account"] == ""   # an agent's list reads nothing
        assert read.call_count == 0
        assert _row(signed, cid)["account"] == "me@example.com"
        assert read.call_args.args[2]["access_token"] == "SECRET"
        _row(signed, cid)
        assert read.call_count == 1                                      # recorded once, never read again


def test_a_failed_owner_read_is_not_retried_on_every_list(signed, connection, ready, store):
    cid = connection(ACME_PROVIDER, actor=OWNER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "SECRET", "expires_at": time.time() + 300}})
    with patch.object(providers, "owner_of", side_effect=Failed("provider_bad_answer", 30)) as read:
        assert _row(signed, cid)["account"] == ""
        assert _row(signed, cid)["account"] == ""
        assert read.call_count == 1


def test_owner_of_makes_the_declared_call_with_the_grant_and_takes_the_path(monkeypatch):
    seen = []

    def call(node, name, args, key, *, person="", hooks=None):
        seen.append((node["name"], name, args, key, person))
        return {"owner": {"email": "me@example.com"}}
    monkeypatch.setattr(declared_call, "call", call)
    assert real_owner_of(ACME, ACME_OAUTH2, {"access_token": "AT"}, OWNER) == "me@example.com"
    assert seen == [("acme-cal", "me.get", {}, "AT", OWNER)]


@pytest.mark.parametrize("answer,path,want", [
    ({"a": {"b": "x"}}, "a.b", "x"), ({"items": [{"id": "p"}, {"id": "q"}]}, "items.1.id", "q"), ({"a": 3}, "a", ""),
    ({"a": {"b": "x"}}, "a.c", ""), ({"items": []}, "items.0.id", ""), ({"a": "line\nbreak"}, "a", ""), ([], "a", ""),
])
def test_at_takes_one_string_or_nothing(answer, path, want):
    assert providers.at(answer, path) == want


def test_the_engine_names_no_product():
    engine = Path(providers.__file__).read_text().replace("from .calendar_sync import calendar_changes", "")   # the sensor route's, borrowed by name
    for word in ("google", "calendar"):
        assert word not in engine.lower(), word


def test_an_unreachable_exchange_is_a_fault_not_a_refusal():
    def down(r):
        raise httpx.ConnectError("down")
    with pytest.raises(UpstreamFault):
        providers.tokens(ACME_OAUTH2, ACME_CLIENT, ceiling=ACME_ALLOW["scopes"], code="c", verifier="v", redirect="r",
                         http=httpx.Client(transport=httpx.MockTransport(down)))


# ---- what a grant may hold; how the exchange leaves ------------------------------------------------------------------------
def test_a_consent_granted_more_than_the_ceiling_is_refused_and_nothing_is_kept(signed, connection, store):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)
    wider = " ".join(ACME_ALLOW["scopes"] + ["https://acme-cal.test/scope/everything"])

    def wire(r):
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "token_type": "Bearer", "expires_in": 3600,
                                         "scope": wider})
    with egress(wire):
        assert signed("human", "GET", path).json()["status"] == "refused"
    assert not store.puts(cid) and _row(signed, cid)["status"] == "awaiting_user"


def test_a_consent_granted_within_the_ceiling_is_kept(signed, connection, store):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)

    def wire(r):
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "token_type": "Bearer", "expires_in": 3600,
                                         "scope": " ".join(ACME_ALLOW["scopes"])})     # all of the ceiling: more than asked, still within
    with egress(wire):
        assert signed("human", "GET", path).json()["status"] == "connected"
    assert store.puts(cid)


def test_a_refresh_granted_more_than_the_ceiling_is_refused_and_nothing_is_written(connection, ready, store, broker):
    cid = connection(ACME_PROVIDER)
    ready(cid)
    store.put(cid, {"owner": OWNER, "value": {"access_token": "old", "refresh_token": "keep-me", "expires_at": 0, "scope": "x"}})
    before = len(store.puts(cid))

    def wire(r):
        return httpx.Response(200, json={"access_token": "fresh", "token_type": "Bearer", "expires_in": 3600,
                                         "scope": "https://acme-cal.test/scope/everything"})
    row = broker.sql("SELECT * FROM connections WHERE id=?", (cid,), one=True)
    with egress(wire), pytest.raises(providers.ProviderError):
        broker.refreshed({"actor": OWNER, "session": "s", "role": "human"}, cid, row, store.get(cid).data["value"], "op")
    assert len(store.puts(cid)) == before


@pytest.mark.parametrize("ip", ["10.0.0.7", "127.0.0.1", "169.254.169.254", "192.168.1.1"])
def test_the_exchange_leaves_only_to_a_public_address(signed, connection, store, ip):
    cid = connection(ACME_PROVIDER)
    path = _consent(signed, cid)
    sent = []

    def wire(r):
        sent.append(r)
        return httpx.Response(200, json={})
    with egress(wire, ip=ip):
        answer = signed("human", "GET", path)
    # nothing leaves and nothing is kept; the endpoint is not reached, so the answer is the fault to retry later, not the person's refusal
    assert answer.status_code == 503 and answer.json()["reason"] == "provider_error"
    assert sent == [] and not store.puts(cid)


def test_a_refresh_leaves_only_to_a_public_address():
    sent = []
    with egress(lambda r: sent.append(r) or httpx.Response(200, json={}), ip="10.1.2.3"), pytest.raises(UpstreamFault):
        providers.refresh(ACME_OAUTH2, ACME_CLIENT, {"refresh_token": "r"}, ceiling=ACME_ALLOW["scopes"])
    assert sent == []


def test_held_names_what_is_outside_the_clients_allow_list():
    allow = {"acme": ACME_ALLOW}
    assert cx.held(ACME, allow) == ""
    assert cx.held(ACME, {"acme": {**ACME_ALLOW, "exchange": ["https://evil.test/t"]}}) == "oauth2 token not allowed"
    assert cx.held(ACME, {"acme": {**ACME_ALLOW, "authorize": ["https://evil.test/a"]}}) == "oauth2 authorize not allowed"
    assert cx.held(ACME, {"acme": {**ACME_ALLOW, "scopes": ACME_OAUTH2["scopes"][:1]}}) == "oauth2 scopes over the ceiling"
    assert cx.held(ACME, {"acme": {**ACME_ALLOW, "params": {"access_type": ["online"], "prompt": ["consent"]}}}) == "oauth2 params not allowed"
    assert cx.held(ACME, {"other": ACME_ALLOW}) == "oauth2 client not allowed"


def test_each_connection_name_is_held_to_its_own_scopes_and_paths():
    """the ceiling is per Connection name as well as per client, so an edit of one Connection on a shared client cannot
    ask for another's scopes or call another's API"""
    two = {**ACME_ALLOW, "connections": {"acme-cal": {"scopes": ACME_OAUTH2["scopes"], "paths": ["/v1/"]},
                                         "acme-mail": {"scopes": ["https://acme-cal.test/scope/items.write"], "paths": ["/mail/"]}}}
    assert cx.held(ACME, {"acme": two}) == ""
    asks_more = copy.deepcopy(ACME)
    asks_more["credential"]["oauth2"]["scopes"] = ACME_OAUTH2["scopes"] + ["https://acme-cal.test/scope/items.write"]
    assert cx.held(asks_more, {"acme": two}) == "oauth2 scopes over the ceiling"        # within the client's, not its name's
    calls_other = copy.deepcopy(ACME)
    calls_other["calls"]["mail.list"] = {"method": "GET", "path": "/mail/messages", "money": False}
    assert cx.fits(calls_other) == "" and cx.held(calls_other, {"acme": two}) == "oauth2 path not allowed"
    look_alike = copy.deepcopy(ACME)
    look_alike["calls"]["x"] = {"method": "GET", "path": "/v1x/items", "money": False}   # a prefix is a whole segment
    assert cx.held(look_alike, {"acme": two}) == "oauth2 path not allowed"
    renamed = {**copy.deepcopy(ACME), "name": "acme-other"}
    assert cx.held(renamed, {"acme": two}) == "oauth2 connection not allowed"
