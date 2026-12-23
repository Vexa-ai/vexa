"""gateway-identity.v1 at the edge — the gateway signs the identity it resolved onto every forward.

meeting-api believes `x-user-*` only with a valid `X-Vexa-Identity` beside it, so
these pin the producer half: every leg that stamps an identity (the buffered REST forward, the SSE
forward, the MCP relay, the `/ws` subscribe-authorization hop) carries a signature over exactly the
identity /internal/validate answered, and a client can neither supply one nor keep one.
"""
import asyncio
import json

import pytest

from fastapi.testclient import TestClient

from vexa_gateway import create_app
from vexa_gateway.admission import identity_token
from conftest import forwarding  # noqa: F401 (a fixture)
from conftest import (SIGNING_KEY, VERIFY_KEY, VALID_KEY, VALID_USER, FakeAuthorizer, FakeDownstream,
                      FakeRedis)

AUTH = {"x-api-key": VALID_KEY}
USER = {**VALID_USER, "workspaces": ["ws_a", "ws_b"], "webhook_url": "https://hooks.example/x",
        "webhook_secret": "whsec", "webhook_events": {"meeting.completed": True}}


def _client(key=SIGNING_KEY, user=USER):
    downstream = FakeDownstream()
    app = create_app(FakeAuthorizer(user=user), downstream, FakeRedis(), identity_key=key)
    return TestClient(app), downstream


def test_a_rest_forward_carries_a_signature_over_the_resolved_identity():
    client, downstream = _client()
    assert client.get("/meetings", headers=AUTH).status_code == 200
    fwd = downstream.last["headers"]
    claims = identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])
    assert claims["sub"] == "7"
    assert claims["email"] == "u@example.com"
    assert claims["scopes"] == ["bot", "tx", "browser"]
    assert claims["limits"] == 3
    assert claims["workspaces"] == ["ws_a", "ws_b"]
    assert claims["webhook_url"] == "https://hooks.example/x"
    assert claims["exp"] - claims["iat"] == identity_token.DEFAULT_TTL_SEC
    # The plain headers ride beside it and say the same thing the signature does.
    assert fwd["x-user-id"] == "7"
    assert fwd["x-user-workspaces"] == "ws_a,ws_b"
    assert json.loads(fwd["x-user-webhook-events"]) == {"meeting.completed": True}


def test_a_client_supplied_signature_never_reaches_the_downstream():
    client, downstream = _client()
    forged = identity_token.sign(identity_token.generate_signing_key(), {"sub": "1"})
    client.get("/meetings", headers={**AUTH, identity_token.HEADER: forged, "x-user-id": "1"})
    fwd = downstream.last["headers"]
    assert fwd[identity_token.HEADER] != forged
    assert identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])["sub"] == "7"


@pytest.mark.parametrize("cls", ["session", "key"])
def test_the_credential_class_is_stamped_from_validate(cls):
    """Identity's `credential_class` rides signed and as `x-user-credential-class`."""
    client, downstream = _client(user={**USER, "credential_class": cls})
    client.get("/meetings", headers=AUTH)
    fwd = downstream.last["headers"]
    assert identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])["credential_class"] == cls
    assert fwd["x-user-credential-class"] == cls
    assert identity_token.credential_class_of(fwd) == cls


def test_the_key_id_is_stamped_from_validate():
    """identity's `key_id` (the key's row id, never the key) rides signed and as `x-user-key-id`."""
    client, downstream = _client(user={**USER, "key_id": 17})
    client.get("/meetings", headers=AUTH)
    fwd = downstream.last["headers"]
    assert identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])["key_id"] == 17
    assert fwd["x-user-key-id"] == "17"
    assert identity_token.key_id_of(fwd) == 17


@pytest.mark.parametrize("kid", [None, 0, -3, "17", True, 1.5])
def test_a_key_id_that_is_not_a_positive_integer_is_not_carried(kid):
    user = {**USER, "key_id": kid} if kid is not None else dict(USER)
    client, downstream = _client(user=user)
    client.get("/meetings", headers=AUTH)
    fwd = downstream.last["headers"]
    assert "key_id" not in identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])
    assert "x-user-key-id" not in fwd
    assert identity_token.key_id_of(fwd) is None


def test_a_delegation_carries_no_key_id():
    claims = identity_token.claims_from_validation(
        {"user_id": 42, "key_id": 17, "delegation": {"regime": "human", "workspaces": []}})
    assert "key_id" not in claims


def test_a_client_sent_key_id_is_stripped():
    client, downstream = _client(user=dict(USER))
    client.get("/meetings", headers={**AUTH, "x-user-key-id": "99"})
    assert "x-user-key-id" not in downstream.last["headers"]


@pytest.mark.parametrize("cls", [None, "", "admin", "Session "])
def test_a_credential_class_outside_the_three_words_is_not_carried(cls):
    user = {**USER, "credential_class": cls} if cls is not None else dict(USER)
    client, downstream = _client(user=user)
    client.get("/meetings", headers=AUTH)
    fwd = downstream.last["headers"]
    assert "credential_class" not in identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])
    assert "x-user-credential-class" not in fwd
    assert identity_token.credential_class_of(fwd) == ""


@pytest.mark.parametrize("key", [SIGNING_KEY, None])
def test_a_client_sent_credential_class_is_stripped(key):
    """`x-user-credential-class` is an `x-user-*` authority header: a client can never claim a session."""
    from vexa_gateway.admission import is_authority_header
    assert is_authority_header("X-User-Credential-Class")
    client, downstream = _client(key=key, user={**USER, "credential_class": "key"})
    client.get("/meetings", headers={**AUTH, "X-User-Credential-Class": "session"})
    assert downstream.last["headers"]["x-user-credential-class"] == "key"
    client, downstream = _client(key=key)          # identity stated no class at all
    client.get("/meetings", headers={**AUTH, "x-user-credential-class": "session"})
    assert "x-user-credential-class" not in downstream.last["headers"]


def test_a_delegated_identity_always_reads_delegation():
    assert identity_token.credential_class_of(
        {"x-user-regime": "human", "x-user-credential-class": "session"}) == "delegation"
    assert identity_token.credential_class_of({"x-user-credential-class": "session"}) == "session"
    assert identity_token.credential_class_of({}) == ""


def test_a_limit_of_zero_is_carried_as_zero():
    """0 bots is a real limit (quota depleted) — it must not collapse into 'no limit'."""
    client, downstream = _client(user={**USER, "max_concurrent": 0})
    client.get("/meetings", headers=AUTH)
    assert identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])["limits"] == 0
    assert downstream.last["headers"]["x-user-limits"] == "0"


def test_a_streamed_forward_is_signed_too(forwarding):
    downstream = FakeDownstream()
    client = TestClient(forwarding(downstream, identity_key=SIGNING_KEY))
    client.post("/account/feed", headers=AUTH, json={"prompt": "hi"})
    assert identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])["sub"] == "7"


def test_the_mcp_relay_is_signed_too():
    client, downstream = _client()
    client.post("/mcp", headers={"Authorization": f"Bearer {VALID_KEY}"}, json={})
    assert identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])["sub"] == "7"


def test_without_a_key_the_edge_forwards_plain_headers_only():
    """The in-process harness shape: no signing key, so nothing is signed — and the services behind
    a real deployment refuse exactly this (their side of the contract)."""
    client, downstream = _client(key=None)
    client.get("/meetings", headers=AUTH)
    assert identity_token.HEADER not in downstream.last["headers"]
    assert downstream.last["headers"]["x-user-id"] == "7"


def test_the_ws_subscribe_authorization_hop_is_signed():
    httpx = pytest.importorskip("httpx")
    from vexa_gateway.adapters import AdminApiAuthorizer

    seen = {}

    def handler(request):
        if request.url.path == "/internal/validate":
            return httpx.Response(200, json=USER)
        seen.update(request.headers)
        return httpx.Response(200, json={"authorized": [], "errors": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    authz = AdminApiAuthorizer(client, "http://admin-api", "http://meeting-api", identity_key=SIGNING_KEY)
    asyncio.run(authz.authorize_subscribe(VALID_KEY, [{"platform": "google_meet", "native_id": "a"}]))
    assert identity_token.verify(VERIFY_KEY, seen[identity_token.HEADER])["sub"] == "7"
    assert seen["x-user-workspaces"] == "ws_a,ws_b"
