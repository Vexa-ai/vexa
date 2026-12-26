"""A provider whose customers each have an address of their own (connect/own_app.py, `org`): the address is the record's, held to the
endings of the reviewed list; a refused token is renewed once; a sign-in nobody uses is renewed by a thread of its own."""
from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import httpx
import threading

import pytest

from test_own_keys import ME, service, world  # noqa: F401
from test_own_oauth import REDIRECT, _callback, _connect, _view
from vexa_broker.connect import own_app as oo
from vexa_broker.connect import own_key as ok
from vexa_broker.connections.grants import Failed, Refused
from vexa_broker.store.port import StoreUnavailable

ORG, SANDBOX = "acme.crm.example.com", "acme--trial.sandbox.crm.example.com"
WEEK = 7 * 86400
#: an invented service: the list that ships names none with such addresses, a newer list brings one
ENTRY = {"title": "Example CRM", "org": {"ends": [".crm.example.com", ".sandbox.crm.example.com"]},
         **{k: "https://{org}/oauth2/" + k for k in ("authorize", "token", "revoke")}, "host": "{org}", "scopes": ["api", "refresh_token"], "params": {},
         "lifetime": 900, "renew_every": WEEK,
         "calls": {"query": {"method": "GET", "path": "/api/records", "reads": "records that a question names", "args": {"q": {"type": "string", "max": 4000}}}}}


RENEWED = [("authorization_code", None), ("refresh_token", "made-up-refresh-1")]


def _later(world, seconds):  # noqa: F811
    now = world.own_keys.clock
    world.own_keys.clock = lambda: now() + seconds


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
    _later(world, 600)
    crm.good = "ended at the provider"
    assert _query(world, rid)["status"] == "ok"
    assert [a[2:] for a in crm.asked if a[2]] == RENEWED


def test_a_service_that_refuses_for_another_reason_is_not_asked_for_tokens_again_and_again(world, crm):  # noqa: F811
    rid = _signed_in(world)
    _later(world, 600)
    said = []
    for _ in range(4):
        crm.good = "nothing it takes"                       # the first time a renewal helps, and right after it a refusal means something else
        said.append(_query(world, rid)["status"])
    assert said == ["ok", "refused", "refused", "refused"]
    assert [a[2:] for a in crm.asked if a[2]] == RENEWED


def test_a_quiet_sign_in_is_renewed_and_its_new_token_kept(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    start = keys.clock()
    keys.oauth.renew_quiet()
    assert crm.n == 1
    for week in (1, 2):
        keys.clock = lambda week=week: start + week * WEEK + 60
        keys.tick()                                         # what destroys ended keys renews nothing: a slow service holds it up in nothing
        assert crm.n == week
        keys.oauth.renew_quiet()
        keys.oauth.renew_quiet()
        assert crm.n == 1 + week
        assert world.broker_.store.get("own-" + rid).data["tokens"]["refresh_token"] == "made-up-refresh-%d" % (1 + week)
    assert crm.asked[-1][3] == "made-up-refresh-2"


def test_a_quiet_sign_in_is_renewed_only_while_its_record_stands(world, crm, monkeypatch):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    _later(world, WEEK + 60)
    for answer in (Failed("core_unavailable", 30), (None, []), ({"by": ME, "body": _record(SANDBOX)}, [])):
        def fetch(*_, answer=answer, **__):
            if isinstance(answer, Exception):
                raise answer
            return answer
        with monkeypatch.context() as m:
            m.setattr(keys.source, "fetch", fetch)
            keys.oauth.renew_quiet()
        assert crm.n == 1
        _later(world, 1801)
        keys.oauth._not_before.clear()
    keys.oauth.renew_quiet()
    assert crm.n == 2 and world.broker_.store.get("own-" + rid).data["state"] == "connected"


def test_a_service_that_is_down_is_asked_once_an_hour(world, crm, service):  # noqa: F811
    _signed_in(world)
    _later(world, WEEK + 60)
    asked = []
    service.answer = lambda r: asked.append(r.url.path) or httpx.Response(503)
    for _ in range(5):
        world.own_keys.oauth.renew_quiet()
    assert asked == ["/oauth2/token"]
    _later(world, 3700)
    world.own_keys.oauth.renew_quiet()
    assert len(asked) == 2


@pytest.mark.parametrize("meanwhile", ["ended", "another app"])
def test_what_changed_while_a_renewal_waits_is_not_written_over(world, crm, service, meanwhile):  # noqa: F811
    rid, store = _signed_in(world), world.broker_.store
    _later(world, 600)
    path, crm.good, seen = "own-" + rid, "ended at the provider", []

    def answer(r):
        if r.url.path == "/oauth2/token":
            if meanwhile == "ended":
                store.delete(path)
            else:
                d = store.get(path).data
                store.put(path, {**d, "client": {**d["client"], "client_secret": "made-up-newer"}, "tokens": None, "state": "pending"})
        if r.url.path == "/oauth2/revoke":
            seen.append(parse_qs(r.content.decode())["token"][0])
        return crm.answer(r)
    service.answer = answer
    with pytest.raises(Refused):
        _query(world, rid)
    now = store.get(path)
    assert now is None if meanwhile == "ended" else (now.data["tokens"], now.data["client"]["client_secret"]) == (None, "made-up-newer")
    assert seen == ["made-up-refresh-2", "made-up-access-2"]          # what nobody keeps is taken back at the service


def test_a_change_of_another_field_meanwhile_stays_and_the_new_token_too(world, crm, service):  # noqa: F811
    rid, store = _signed_in(world), world.broker_.store
    _later(world, 600)
    path, crm.good = "own-" + rid, "ended at the provider"

    def answer(r):
        if r.url.path == "/oauth2/token":
            store.put(path, {**store.get(path).data, "group_name": "Renamed"})
        return crm.answer(r)
    service.answer = answer
    assert _query(world, rid)["status"] == "ok"
    d = store.get(path).data
    assert (d["group_name"], d["tokens"]["refresh_token"]) == ("Renamed", "made-up-refresh-2")


def test_a_disconnect_takes_the_tokens_back_at_the_customers_own_address(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    keys.oauth.revoke_inline = True
    keys.disconnect(rid, ME, {"actor": ME, "session": "s", "role": "human"})
    assert [(h, path) for h, path, *_ in crm.asked if path.endswith("revoke")] == [(ORG, "/oauth2/revoke")] * 2


def test_a_record_that_names_another_address_after_the_sign_in_gets_nothing(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    before = len(crm.asked)
    kept = world.broker_.store.get("own-" + rid).data
    for org in (SANDBOX, "evil.example.com"):
        with pytest.raises(Refused):
            keys.oauth._as_agreed(rid, {**kept, "hash": ok.digest(rid, {**kept["spec"], "org": org})})
    with pytest.raises(Refused):
        keys.oauth.use({"record": rid, "call": "query", "args": {}, "as": ME}, {**kept, "spec": {**kept["spec"], "org": "evil.example.com"}})
    assert len(crm.asked) == before


@pytest.mark.parametrize("ends", [[".zendesk.example"], [".okta.example", ".crm.example.com"], [".my.crm.example.com"]])
def test_endings_a_service_has(ends):
    assert oo.read({"contract": "own_oauth_providers.v1", "providers": {"x": {**ENTRY, "org": {"ends": ends}}}})


@pytest.mark.parametrize("ends", [[".com"], [".co.uk"], [".com.au"], [".crm.example.com", ".0.0.1"], [".crm.example.com", ".uk"], ["crm.example.com"]])
def test_endings_too_wide_wherever_they_stand_in_the_list(ends):
    with pytest.raises(ValueError):
        oo.read({"contract": "own_oauth_providers.v1", "providers": {"x": {**ENTRY, "org": {"ends": ends}}}})


def test_reading_a_list_leaves_it_as_it_was_given():
    given = {"contract": "own_oauth_providers.v1", "providers": {"x": {**ENTRY}}}
    oo.read(given)
    assert "client_auth" not in given["providers"]["x"]


@pytest.mark.parametrize("change", [{"org": {"ends": [".com"]}}, {"org": {"ends": []}}, {"host": "login.crm.example.com"}, {"token": "https://evil.example/{org}"}, {"lifetime": 1}])
def test_a_list_with_a_loose_address_does_not_load(change):
    with pytest.raises(ValueError):
        oo.read({"contract": "own_oauth_providers.v1", "providers": {"x": {**ENTRY, **change}}})


HUMAN = {"actor": ME, "session": "s", "role": "human"}


def test_one_record_that_cannot_be_read_does_not_keep_the_others_from_being_renewed(world, crm, monkeypatch):  # noqa: F811
    rid, store = _signed_in(world), world.broker_.store
    _later(world, WEEK + 60)
    ix = world.own_keys._index()
    monkeypatch.setattr(world.own_keys, "_index", lambda: {"c": {"0" * 8: [ME, None, "x"], **ix["c"]}})
    get = store.get
    monkeypatch.setattr(store, "get", lambda path, **k: (_ for _ in ()).throw(StoreUnavailable("integrity")) if path == "own-" + "0" * 8 else get(path, **k))
    world.own_keys.oauth.renew_quiet()
    assert crm.n == 2 and store.get("own-" + rid).data["tokens"]["refresh_token"] == "made-up-refresh-2"


def _on_the_way(world):  # noqa: F811
    """a sign-in at the service's own page: the record, and the state it comes back with"""
    rid = world.core_.put(_record())
    return rid, parse_qs(urlsplit(_connect(world, rid, client="made-up-client").json()["authorize_url"]).query)["state"][0]


def _when_asked_for_tokens(crm, service, act):  # noqa: F811
    taken = []

    def answer(r):
        if r.url.path == "/oauth2/token":
            act()
        if r.url.path == "/oauth2/revoke":
            taken.append(parse_qs(r.content.decode())["token"][0])
        return crm.answer(r)
    service.answer = answer
    return taken


def test_a_disconnect_while_the_service_answers_the_sign_in_stays(world, crm, service):  # noqa: F811
    rid, state = _on_the_way(world)
    taken = _when_asked_for_tokens(crm, service, lambda: world.own_keys.disconnect(rid, ME, HUMAN))
    assert _callback(world, state).json().get("status") != "connected"
    assert world.broker_.store.get("own-" + rid) is None and rid not in world.own_keys._index()["c"]
    assert taken == ["made-up-refresh-1", "made-up-access-1"]


def test_a_new_start_after_an_end_is_not_taken_for_the_old_one(world, crm, service):  # noqa: F811
    """a store counts versions from one again after a delete, and the same app is given again: only the generation tells the two apart"""
    rid, state = _on_the_way(world)

    def again():
        world.own_keys.disconnect(rid, ME, HUMAN)
        _connect(world, rid, client="made-up-client")
    _when_asked_for_tokens(crm, service, again)
    before = world.broker_.store.get("own-" + rid).data["generation"]
    assert _callback(world, state).json().get("status") != "connected"
    d = world.broker_.store.get("own-" + rid).data
    assert (d["state"], d["tokens"]) == ("pending", None) and d["generation"] != before


def test_the_same_app_given_again_while_a_renewal_waits_keeps_the_renewed_token(world, crm, service):  # noqa: F811
    rid = _signed_in(world)
    _later(world, 600)
    crm.good = "ended at the provider"
    _when_asked_for_tokens(crm, service, lambda: _connect(world, rid, client="made-up-client"))
    assert _query(world, rid)["status"] == "ok"
    assert world.broker_.store.get("own-" + rid).data["tokens"]["refresh_token"] == "made-up-refresh-2"


@pytest.mark.parametrize("lost", ["the write", "only its answer"])
def test_a_store_that_does_not_answer_once_loses_no_renewed_token(world, crm, monkeypatch, lost):  # noqa: F811
    rid, store = _signed_in(world), world.broker_.store
    _later(world, 600)
    crm.good, put, failed = "ended at the provider", store.put, []

    def once(path, data, **k):
        if path == "own-" + rid and not failed:
            failed.append(path)
            if lost == "only its answer":
                put(path, data, **k)
            raise StoreUnavailable("transport")
        return put(path, data, **k)
    monkeypatch.setattr(store, "put", once)
    monkeypatch.setattr(oo, "PUT_PAUSE", 0)
    assert _query(world, rid)["status"] == "ok" and failed
    assert store.get("own-" + rid).data["tokens"]["refresh_token"] == "made-up-refresh-2"


@pytest.mark.parametrize("answer, said, state", [
    (httpx.Response(400, json={"error": "invalid_grant"}), Refused, "needs_reconnect"),
    (httpx.Response(401, json={"error": "invalid_client"}), Refused, "connected"),
    (httpx.Response(403, text="<html>blocked</html>"), Failed, "connected"),
    (httpx.Response(302, headers={"location": "https://elsewhere.example"}), Failed, "connected"),
    (httpx.Response(400, json=["odd"]), Failed, "connected")])
def test_only_the_services_own_word_ends_a_sign_in(world, crm, service, answer, said, state):  # noqa: F811
    rid = _signed_in(world)
    _later(world, 1000)
    service.answer = lambda r: answer
    with pytest.raises(said):
        _query(world, rid)
    assert world.broker_.store.get("own-" + rid).data["state"] == state


def test_an_app_agreed_for_one_address_is_not_used_at_another(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    keys.oauth.revoke_inline = True
    world.core_.records[rid][0]["body"] = _record(SANDBOX)
    assert _view(world, rid).json()["client"] is None
    assert _connect(world, rid, client="made-up-client", secret="").json().get("status") != "authorize"        # the kept secret is not sent there
    old = world.broker_.store.get("own-" + rid).data
    assert _connect(world, rid, client="made-up-client").json()["status"] == "authorize"
    d = world.broker_.store.get("own-" + rid).data
    assert (d["tokens"], d["state"], d["spec"]["org"]) == (None, "pending", SANDBOX)
    assert [(h, path) for h, path, *_ in crm.asked if path.endswith("revoke")] == [(ORG, "/oauth2/revoke")] * 2
    with pytest.raises(Refused):
        keys.oauth.use({"record": rid, "call": "query", "args": {}, "as": ME}, old)
    assert SANDBOX not in {h for h, *_ in crm.asked}


def test_a_token_that_lives_a_few_minutes_is_not_renewed_at_every_call(world, crm, monkeypatch):  # noqa: F811
    monkeypatch.setitem(oo.PROVIDERS["example-crm"], "lifetime", 240)
    rid = _signed_in(world)
    for _ in range(3):
        assert _query(world, rid)["status"] == "ok"
    assert crm.n == 1
    _later(world, 150)
    assert _query(world, rid)["status"] == "ok" and crm.n == 2


def test_a_call_that_waited_while_another_address_was_agreed_goes_nowhere(world, crm):  # noqa: F811
    rid, keys = _signed_in(world), world.own_keys
    old = world.broker_.store.get("own-" + rid).data
    world.core_.records[rid][0]["body"] = _record(SANDBOX)
    _connect(world, rid, client="made-up-client")
    world.broker_.store.put("own-" + rid, {**world.broker_.store.get("own-" + rid).data, "tokens": old["tokens"], "state": "connected"})
    asked = len(crm.asked)
    with pytest.raises(Refused, match="changed"):
        keys.oauth._fresh(rid, oo.provider_of(old["spec"]), old["hash"])
    assert len(crm.asked) == asked


def test_a_consent_begun_before_an_end_or_another_address_is_not_taken(world, crm):  # noqa: F811
    """the code of the first consent would go, with its verifier, where the person agreed to something else since"""
    rid, first = _on_the_way(world)
    world.own_keys.disconnect(rid, ME, HUMAN)
    _connect(world, rid, client="made-up-client")
    asked = len(crm.asked)
    assert _callback(world, first).json().get("status") != "connected"
    second = parse_qs(urlsplit(_connect(world, rid, client="made-up-client").json()["authorize_url"]).query)["state"][0]
    world.core_.records[rid][0]["body"] = _record(SANDBOX)
    _connect(world, rid, client="made-up-client")
    assert _callback(world, second).json().get("status") != "connected"
    assert len(crm.asked) == asked


def test_two_consents_of_one_agreement_are_both_good(world, crm):  # noqa: F811
    rid, first = _on_the_way(world)
    _connect(world, rid, client="made-up-client")
    assert _callback(world, first).json()["status"] == "connected"


def test_a_new_secret_of_the_same_app_takes_nothing_back(world, crm):  # noqa: F811
    rid = _signed_in(world)
    world.own_keys.oauth.revoke_inline = True
    assert _connect(world, rid, client="made-up-client", secret="another-made-up-secret").json()["status"] == "authorize"
    assert world.broker_.store.get("own-" + rid).data["tokens"] is None
    assert not [path for _, path, *_ in crm.asked if path.endswith("revoke")]


def test_one_ended_record_that_cannot_be_read_does_not_keep_the_others(world, crm, monkeypatch):  # noqa: F811
    rids, store = [_signed_in(world), _signed_in(world, SANDBOX)], world.broker_.store
    world.core_.records.clear()
    get = store.get
    first = next(iter(world.own_keys._index()["c"]))
    monkeypatch.setattr(store, "get", lambda path, **k: (_ for _ in ()).throw(StoreUnavailable("integrity")) if path == "own-" + first else get(path, **k))
    assert world.own_keys.tick() == 1
    assert list(world.own_keys._index()["c"]) == [first] and get("own-" + next(r for r in rids if r != first)) is None


def test_the_look_and_the_write_are_one(world, crm, monkeypatch):  # noqa: F811
    """an end that comes between them waits: without the lock a renewed token would be written after it"""
    rid, store = _signed_in(world), world.broker_.store
    rec, put, others = store.get("own-" + rid), store.put, []

    def between(path, data, **k):
        if path == "own-" + rid and not others:
            others.append(threading.Thread(target=world.own_keys.disconnect, args=(rid, ME, HUMAN)))
            others[0].start()
            others[0].join(0.3)
            assert others[0].is_alive() and store.get("own-" + rid) is not None
        return put(path, data, **k)
    monkeypatch.setattr(store, "put", between)
    assert world.own_keys.oauth._put_if_same(rid, rec, {"state": "connected", "group_name": "x"})
    others[0].join(5)
    assert store.get("own-" + rid) is None


def test_a_core_that_does_not_answer_costs_a_quiet_sign_in_no_hour(world, crm, monkeypatch):  # noqa: F811
    rid, fetch = _signed_in(world), world.own_keys.source.fetch
    _later(world, WEEK + 60)
    monkeypatch.setattr(world.own_keys.source, "fetch", lambda *a, **k: (_ for _ in ()).throw(Failed("core")))
    world.own_keys.oauth.renew_quiet()
    assert crm.n == 1
    monkeypatch.setattr(world.own_keys.source, "fetch", fetch)
    world.own_keys.oauth.renew_quiet()
    assert crm.n == 2 and store_token(world, rid) == "made-up-refresh-2"


def store_token(world, rid):  # noqa: F811
    return world.broker_.store.get("own-" + rid).data["tokens"]["refresh_token"]
