"""The agent role acts only for a person in the loop.

A worker dispatched without a person (a delegated identity whose regime is not ``human``) may list
connections and grants, and revoke, and nothing else: no setup, no grant, no hook. agent-api refuses
the same verbs; the broker checks the gateway's signed identity itself, so the rule holds without
it. (The read, draft, call, prepare, request and preferences verbs these tests once covered were
deleted with their routes on R21.)
"""
import pytest

from conftest import GATEWAY_KEY, VEXA

from credential_broker import identity_token


def _worker(regime, actor="product-user"):
    claims = {"sub": actor, "scopes": ["bot", "tx"], "delegation": {"regime": regime, "workspaces": "*"}}
    return identity_token.sign(GATEWAY_KEY, claims)


@pytest.fixture
def cid(connection):
    return connection("acme_cal", "Calendar")


UNWATCHED_REFUSED = [
    ("POST", "/api/setup", {"provider": "acme_cal", "label": "x"}),
    ("POST", "/api/sensor-grants", {"days": 30}),
    ("POST", "/api/hooks", {"label": "x", **VEXA}),
]


@pytest.mark.parametrize("regime", ["autonomous", "", "HUMANISH"])
@pytest.mark.parametrize("method,path,body", UNWATCHED_REFUSED)
def test_a_worker_without_a_person_is_refused(signed, cid, regime, method, path, body):
    r = signed("agent", method, path.format(cid=cid), body, identity=_worker(regime))
    assert r.status_code == 403
    assert r.json()["detail"] == "This session runs without a person in the loop"


def test_a_worker_without_a_person_may_list(signed, cid):
    r = signed("agent", "GET", "/api/connections", identity=_worker("autonomous"))
    assert r.status_code == 200 and r.json()["connections"][0]["id"] == cid


def test_a_worker_with_a_person_in_the_loop_is_served(signed, cid):
    r = signed("agent", "POST", "/api/setup", {"provider": "acme_cal", "label": "x"}, identity=_worker("human"))
    assert r.status_code == 200
    r = signed("agent", "POST", "/api/setup", {"provider": "acme_cal", "label": "y"}, identity=_worker("Human"))
    assert r.status_code == 200


def test_the_consent_asks_for_no_extra_grant(signed, connection):
    cid = connection("acme_cal")
    r = signed("human", "POST", f"/api/connections/{cid}/authorize", {"grant": "calendar_write"})
    assert r.status_code == 409 and "authorize_url" not in r.text


# ── ADR-0048 decision 4: a turn other people read reaches no connection of its person's ────────
def _shared_worker(actor="product-user"):
    claims = {"sub": actor, "scopes": ["bot", "tx"],
              "delegation": {"regime": "human", "workspaces": ["team"], "shared": True}}
    return identity_token.sign(GATEWAY_KEY, claims)


@pytest.mark.parametrize("method,path,body", UNWATCHED_REFUSED + [("GET", "/api/connections", None)])
def test_a_shared_turn_is_refused_every_connection_verb(signed, cid, method, path, body):
    r = signed("agent", method, path.format(cid=cid), body, identity=_shared_worker())
    assert r.status_code == 403
    assert r.json()["detail"] == identity_token.SHARED_REFUSAL


def test_a_private_turn_with_a_person_is_still_served(signed, cid):
    r = signed("agent", "GET", "/api/connections", identity=_worker("human"))
    assert r.status_code == 200
