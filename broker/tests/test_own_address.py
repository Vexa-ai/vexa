"""A service where each company has an address of its own: a person signs in at the one they say, their key goes to their company's and to no other, and a
key that is not taken is renewed once. Salesforce is a_salesforce.py; nothing reaches a network."""
from __future__ import annotations

import json
import time
import urllib.parse
from types import SimpleNamespace

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from a_salesforce import API, LOGIN, SANDBOX, THEIRS, Salesforce
from test_credential_account import Conns, Writer
from test_declared_connection import BROKER_ID, FakeCore, GRANT, PERSON, PUBLIC_IP
from vexa_broker.calls import declared_call, mail_form, request as rr
from vexa_broker.connections import catalog as cx, grants as gr, own_address
from vexa_broker.google import providers

O = {"client": "salesforce", "authorize": "https://%s/services/oauth2/authorize" % LOGIN, "token": "https://%s/services/oauth2/token" % LOGIN,
     "scopes": ["api", "refresh_token"], "params": {"prompt": "consent"}, "account": {"call": "config.read", "at": "user_email"}}
CRM = {"kind": "Connection", "name": "their-crm", "host": "{org}", "auth": "person", "grant_days": 365, "credential": {"provider": "their_crm", "oauth2": O},
       "calls": {"config.read": {"method": "GET", "path": API + "/config", "money": False},
                 "hello": {"method": "POST", "path": API + "/connection", "args": [], "fixed": {"state": "connected"}, "money": False},
                 "meeting.put": {"method": "PUT", "path": API + "/meetings/{id}", "args": ["id", "updated_at", "status", "guest_emails"], "money": False},
                 "recap.put": {"method": "PUT", "path": API + "/recaps/{id}", "args": ["id", "updated_at", "text"], "money": False}}}
CLIENT = {"client_id": "made-up", "client_secret": "made-up-too"}
MEETING = {"id": "m1", "updated_at": "2030-03-01T10:00:00Z", "status": "completed", "guest_emails": ["ruth@otter.example.test", "anna@heron.example.test"]}


@pytest.fixture
def there(monkeypatch, broker):
    salesforce = Salesforce()
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(salesforce.answers))
    monkeypatch.setattr(declared_call, "RESOLVER", lambda host: [PUBLIC_IP])
    monkeypatch.setattr(declared_call, "CAPS", declared_call.Caps())
    monkeypatch.setattr(broker, "offers", lambda provider: True)
    monkeypatch.setitem(cx.PINS, "their-crm", {"host": "{org}", "key_header": None, "provider": "their_crm", "calls": {name: cx.digest(call) for name, call in CRM["calls"].items()}})
    return salesforce


@pytest.fixture
def anna(there, broker, connection, ready):
    """Anna signed in at login.salesforce.com, and has her Grant"""
    door = rr.Door(broker, core_public_key=Ed25519PrivateKey.generate().public_key(), broker_id=BROKER_ID, grants=FakeCore(), kept=rr.KeptAnswers(broker), cap=mail_form.DraftCap())
    door.grants.add(GRANT, connection="their-crm", state="active")
    door.connections, door.writer = Conns(CRM), Writer()
    broker.renewed = lambda row, value: providers.refresh(O, CLIENT, value, ceiling=O["scopes"])
    account = connection("their_crm", "their-crm", actor=PERSON)
    ready(account)
    value = providers.tokens(own_address.sign_in_at(O, ""), CLIENT, ceiling=O["scopes"], code="c", verifier="v", redirect="https://app.example.test/back")
    broker.put(account, {"value": value}, owner=PERSON)

    def asks(call, **args):
        return door.run_listed({"connection": "their-crm", "call": call, "args": args, "as": PERSON, "grant": GRANT, "run_as": None}, door.connections.get("their-crm"))
    return SimpleNamespace(asks=asks, kept=lambda: broker.get(account, owner=PERSON).data["value"], keeps=lambda value: broker.put(account, {"value": value}, owner=PERSON))


def no(reason, asks, *what, **args):
    with pytest.raises((gr.Refused, gr.Failed)) as wrong: asks(*what, **args)
    assert wrong.value.reason == reason
    return wrong.value


# ---- where they sign in

@pytest.mark.parametrize("where, host", [("", LOGIN), (SANDBOX, SANDBOX), (THEIRS, THEIRS), ("heron--test.sandbox.my.salesforce.com", "heron--test.sandbox.my.salesforce.com")])
def test_a_person_signs_in_where_they_say(where, host):
    at = own_address.sign_in_at(O, where)
    link = urllib.parse.urlsplit(providers.authorize(at, CLIENT, "https://app.example.test/back", "vxc_state", "challenge"))
    assert (link.scheme, link.netloc, link.path) == ("https", host, "/services/oauth2/authorize")
    assert urllib.parse.urlsplit(at["token"]).netloc == host


@pytest.mark.parametrize("where", ["evil.example", "my.salesforce.com", ".my.salesforce.com", "heron.my.salesforce.com.evil.example", "evil.example/heron.my.salesforce.com",
                                   "evil.example#.my.salesforce.com", "anna@heron.my.salesforce.com", "heron.my.salesforce.com:8443", "HERON.my.salesforce.com", "a_b.my.salesforce.com",
                                   "salesforce.com", "heron.my.salesforce.com\n"])
def test_and_nowhere_else(where):
    """else the secret of our app, and then a person's key, would go to whoever wrote the address"""
    with pytest.raises(ValueError): own_address.sign_in_at(O, where)


def test_a_service_with_one_address_takes_no_other():
    with pytest.raises(ValueError): own_address.sign_in_at({**O, "client": "google"}, THEIRS)


# ---- where their key goes

def test_a_call_goes_to_the_address_that_the_sign_in_named(there, anna):
    assert anna.asks("meeting.put", **MEETING)["result"] == "filed"
    host, method, path, body = there.asked[-1]
    assert (host, method, path) == (THEIRS, "PUT", API + "/meetings/m1")
    assert json.loads(body) == {name: value for name, value in MEETING.items() if name != "id"}


@pytest.mark.parametrize("url", ["https://evil.example", "http://heron.my.salesforce.com", "https://heron.my.salesforce.com@evil.example", "https://heron.my.salesforce.com:444", None, 7])
def test_a_sign_in_that_names_another_address_keeps_nothing(there, url):
    given = there.gives
    there.gives = lambda: {**given(), "instance_url": url}
    with pytest.raises(providers.UpstreamFault):
        providers.tokens(own_address.sign_in_at(O, ""), CLIENT, ceiling=O["scopes"], code="c", verifier="v", redirect="r")


def test_what_is_kept_is_looked_at_again_before_a_key_goes_out(there, anna):
    anna.keeps({**anna.kept(), "org": "evil.example"})
    asked = len(there.asked)
    no("account_reconnect", anna.asks, "config.read")
    assert len(there.asked) == asked


# ---- a key that is not taken

def test_after_a_401_it_is_renewed_once_and_asked_again(there, anna):
    anna.asks("meeting.put", **MEETING)
    there.ends_the_tokens()
    assert anna.asks("recap.put", id="m1", updated_at="2030-03-01T10:05:00Z", text="They begin in May.")["result"] == "filed"
    assert [path for _, _, path, _ in there.asked[-3:]] == [API + "/recaps/m1", "/services/oauth2/token", API + "/recaps/m1"]
    assert anna.kept()["refresh_token"] == there.renews and anna.kept()["org"] == THEIRS


def test_a_post_is_never_sent_a_second_time(there, anna):
    there.ends_the_tokens()
    no("provider_refused", anna.asks, "hello")
    assert [path for _, _, path, _ in there.asked].count(API + "/connection") == 1
    assert anna.asks("hello")["user_email"] == there.person                                  # it was renewed for the next one


def test_a_new_key_that_is_not_taken_either_asks_for_the_person(there, anna):
    there.next_answers.extend([(401, {}, []), (401, {}, [])])
    no("account_reconnect", anna.asks, "config.read")


def test_a_renewal_whose_answer_got_lost_asks_for_the_person(there, anna):
    """the old one was used, and to use it again ends the new one as well: nobody but the person can sign in anew"""
    anna.keeps({**anna.kept(), "expires_at": time.time() - 1})
    there.loses_the_next_renewal()
    assert isinstance(no("provider_unavailable", anna.asks, "config.read"), gr.Failed)
    no("account_reconnect", anna.asks, "config.read")


def test_it_is_renewed_where_it_was_given(there, broker):
    value = providers.tokens(own_address.sign_in_at(O, SANDBOX), CLIENT, ceiling=O["scopes"], code="c", verifier="v", redirect="r")
    providers.refresh(O, CLIENT, value, ceiling=O["scopes"])
    assert [(host, path) for host, _, path, _ in there.asked] == [(SANDBOX, "/services/oauth2/token")] * 2


# ---- each no in its own word

def test_each_no_is_told_apart(there, anna):
    there.next_answers.extend([(403, {}, []), (400, {}, {"message": "updated_at is missing."}), (429, {"Retry-After": "120"}, []), (503, {"Retry-After": "600"}, []), (503, {}, [])])
    no("provider_not_allowed", anna.asks, "config.read")
    no("provider_refused", anna.asks, "config.read")
    assert no("rate_limited", anna.asks, "config.read").retry_after == 120
    assert no("provider_unavailable", anna.asks, "config.read").retry_after == 600
    assert no("provider_unavailable", anna.asks, "config.read").retry_after == 30


# ---- the way through the Broker's own doors

def test_the_state_says_where_the_code_is_traded(there, broker, signed, connection, monkeypatch):
    monkeypatch.setattr(broker, "oauth", lambda provider: (CRM, O, CLIENT))
    monkeypatch.setattr(broker, "ceiling", lambda node: O["scopes"])
    monkeypatch.setattr(broker, "unechoed", lambda node: [])
    account = connection("their_crm", "their-crm")
    path = "/api/connections/%s/authorize" % account
    assert signed("human", "POST", path, {"where": "evil.example"}).status_code == 400
    link = signed("human", "POST", path, {"where": THEIRS}).json()["authorize_url"]
    asked = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(link).query))
    assert link.startswith("https://%s/services/oauth2/authorize?" % THEIRS) and asked["code_challenge_method"] == "S256"
    done = signed("human", "GET", "/api/auth/callback?" + urllib.parse.urlencode({"state": asked["state"], "code": "c"}))
    assert done.json()["status"] == "connected", done.text
    assert (there.asked[0][0], there.asked[0][2]) == (THEIRS, "/services/oauth2/token")
    kept = broker.get(account, owner="product-user").data["value"]
    assert (kept["org"], kept["where"]) == (THEIRS, THEIRS)
