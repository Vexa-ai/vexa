"""What this edge does with identity's answers, fed the identity.v1 goldens over HTTP.

Identity's own tests hold `/internal/validate` and its internal routes to the same goldens, so a field renamed
on either side fails one of the two. The answers go through the real resolver, the real app and the real
service door, and are judged by the identity the gateway signs onto the forward. The expected values are read
from the golden, never written here.
"""
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import SIGNING_KEY, VERIFY_KEY, FakeDownstream, FakeRedis
from vexa_gateway import create_app
from vexa_gateway.adapters import AdminApiAuthorizer
from vexa_gateway.admission import identity_token
from vexa_gateway.service_door.app import create_door_app
from vexa_gateway.service_door.calls import FLOWS_OUTBOUND

ADMIN = "http://admin-api:8001"
FLOWS_KEY = "flows-key-0123456789abcdef0123456789abcdef"
INTERNAL = "internal-0123456789abcdef0123456789abcdef"
GOLDEN = next(p for p in Path(__file__).resolve().parents
              if (p / "meetings" / "gateway").is_dir()) / "meetings/shared/contracts/identity.v1/golden"
ANSWERS = sorted(p.name[:-len(".json")] for p in GOLDEN.glob("ValidateResponse.*.json"))
PEOPLE = [name for name in ANSWERS if ".delegation" not in name]
WORKERS = [name for name in ANSWERS if ".delegation" in name]

#: A golden field, and the claim it is signed as.
CLAIMS = {"email": "email", "scopes": "scopes", "max_concurrent": "limits", "workspaces": "workspaces",
          "writable_workspaces": "writable_workspaces", "webhook_url": "webhook_url",
          "webhook_secret": "webhook_secret", "webhook_events": "webhook_events",
          "credential_class": "credential_class", "key_id": "key_id"}


def _golden(name):
    return json.loads((GOLDEN / f"{name}.json").read_text())


def _edge(name):
    """The shipped app over the real resolver, with identity answering one golden."""
    asked = []

    def identity(request):
        asked.append(json.loads(request.content))
        return httpx.Response(200, json=_golden(name))

    resolver = AdminApiAuthorizer(httpx.AsyncClient(transport=httpx.MockTransport(identity)), ADMIN,
                                  "http://meeting-api:8080")
    downstream = FakeDownstream()
    return TestClient(create_app(resolver, downstream, FakeRedis(), identity_key=SIGNING_KEY)), downstream, asked


def _expected(answer):
    """The claims an answer is signed as: every field it states, but for an empty list or a null cap."""
    return {claim: answer[field] for field, claim in CLAIMS.items() if answer.get(field) not in (None, [], "")}


def _signed(claims):
    return {claim: claims[claim] for claim in CLAIMS.values() if claim in claims}


def test_there_are_answers_of_both_kinds():
    assert PEOPLE and WORKERS


@pytest.mark.parametrize("name", PEOPLE)
def test_a_persons_answer_is_signed_onto_the_forward_its_scopes_allow(name):
    answer = _golden(name)
    client, downstream, asked = _edge(name)
    r = client.get("/meetings", headers={"x-api-key": "vxa_bot_key"})
    if not {"bot", "tx"} & set(answer["scopes"]):
        assert r.status_code == 403 and downstream.last is None
        return
    assert r.status_code == 200
    assert set(asked[0]) == set(_golden("ValidateRequest.token")) and asked[0]["token"] == "vxa_bot_key"
    claims = identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])
    assert claims["sub"] == str(answer["user_id"])
    assert _signed(claims) == _expected(answer)
    assert "delegation" not in claims


@pytest.mark.parametrize("name", PEOPLE)
def test_a_person_reads_their_own_standing(name):
    answer = _golden(name)
    client, _, _ = _edge(name)
    me = client.get("/auth/me", headers={"x-api-key": "vxa_bot_key"}).json()
    for field in ("user_id", "email", "scopes", "max_concurrent", "is_admin"):
        assert me[field] == answer[field], field
    assert me["admin_account"] is answer.get("admin_account", False)


@pytest.mark.parametrize("name", WORKERS)
def test_a_workers_answer_keeps_its_ceiling(name):
    """The person's REST routes are closed to a worker, and on the MCP the ceiling is signed whole."""
    answer = _golden(name)
    client, downstream, _ = _edge(name)
    assert client.get("/meetings", headers={"x-api-key": "vxd_a.worker.token"}).status_code == 403
    assert client.post("/mcp", headers={"Authorization": "Bearer vxd_a.worker.token"}, json={}).status_code == 200
    claims = identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])
    assert claims["sub"] == str(answer["user_id"])
    assert _signed(claims) == _expected(answer)
    assert claims["delegation"] == answer["delegation"]


def test_the_service_door_signs_who_a_person_is():
    answer, paths = _golden("PersonIdentity.member"), _golden("InternalPaths.all")
    person, forwards = answer["user_id"], []

    def upstream(request):
        if request.url.path == paths["PersonIdentity"].format(user_id=person):
            return httpx.Response(200, json=answer)
        if request.url.host == "admin-api":
            return httpx.Response(404, json={"detail": "Not Found"})
        forwards.append(request)
        return httpx.Response(200, json={})

    door = create_door_app(flows_key=FLOWS_KEY, internal_secret=INTERNAL, identity_key=SIGNING_KEY,
                           upstreams={"identity": ADMIN, "meetings": "http://meeting-api:8080"},
                           flows_api_url="http://flows-api:8090",
                           client=httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    with TestClient(door) as client:
        r = client.get("/meetings/bots", headers={"X-Vexa-Service-Key": FLOWS_KEY, "X-User-Id": str(person)})
    assert r.status_code == 200, r.text
    claims = identity_token.verify(VERIFY_KEY, forwards[0].headers[identity_token.HEADER])
    assert claims["sub"] == str(person)
    assert {**_signed(claims), "scopes": []} == {**_expected(answer), "scopes": []}


@pytest.mark.parametrize("shape", ["PersonEmail", "PersonAdmin"])
def test_the_service_door_lets_the_listed_lookups_through(shape):
    template = _golden("InternalPaths.all")[shape].replace("{user_id}", "{}")
    assert ("GET", template) in FLOWS_OUTBOUND["identity"]
