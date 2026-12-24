"""A worker's delegation token is an MCP credential — one MCP server, one auth path.

ADR-0037 §2: the gateway assembles ONE MCP server and refuses what it cannot authenticate. A
delegation token (`vxd_…`) is resolved by identity through the same Authorizer port as an API key
(`/internal/validate` verifies its signature, audience and expiry, and answers with the person plus
the dispatch's ceiling); the gateway then signs that identity onto the forward like every other.
There is no second upstream for it and no branch that skips authentication or the rate limiter.

It is ADMITTED on `/mcp` only. The MCP's tools call back into the edge with the same bearer and the
identity the edge signed onto the `/mcp` hop (`X-Vexa-Internal-Mcp-Identity`); that re-entry is
admitted on the routes the MCP's tools call back into (`"mcp_reentry": true` in their routes.v1
rows), and nothing else a worker sends with its token is.
"""
from fastapi.testclient import TestClient

from vexa_gateway import create_app
from vexa_gateway.admission import identity_token
from conftest import forwarding  # noqa: F401 (a fixture)
from conftest import (SIGNING_KEY, VERIFY_KEY, FakeAuthorizer, FakeDownstream,
                      FakeRedis, VALID_KEY)

DELEGATED = "vxd_header.payload.signature"
DELEGATED_USER = {"user_id": 42, "scopes": ["bot", "tx"], "max_concurrent": 3,
                  "email": "ada@example.com",
                  "delegation": {"regime": "autonomous", "workspaces": ["ws_1"], "target": "ws_1"}}


def _client(user=DELEGATED_USER, key=DELEGATED, rate_limiter=None):
    downstream = FakeDownstream()
    app = create_app(FakeAuthorizer(user=user, valid_key=key), downstream, FakeRedis(),
                     identity_key=SIGNING_KEY, rate_limiter=rate_limiter)
    return TestClient(app), downstream


def test_a_delegation_bearer_reaches_the_one_assembled_mcp_with_a_signed_identity():
    client, downstream = _client()
    r = client.post("/mcp", headers={"Authorization": f"Bearer {DELEGATED}",
                                     "X-User-Id": "victim", "X-Admin-API-Key": "injected"}, json={})
    assert r.status_code == 200
    fwd = downstream.last
    assert fwd["url"] == "http://mcp:8010/mcp"
    claims = identity_token.verify(VERIFY_KEY, fwd["headers"][identity_token.HEADER])
    assert claims["sub"] == "42"
    assert claims["delegation"] == {"regime": "autonomous", "workspaces": ["ws_1"], "target": "ws_1"}
    assert fwd["headers"]["x-user-id"] == "42"
    assert fwd["headers"]["x-user-regime"] == "autonomous"
    assert "x-admin-api-key" not in fwd["headers"]


def test_an_unknown_delegation_bearer_is_refused_before_any_forward():
    client, downstream = _client()
    r = client.post("/mcp", headers={"Authorization": "Bearer vxd_forged.x.y"}, json={})
    assert r.status_code == 401
    assert downstream.last is None


def test_a_delegation_bearer_is_rate_limited_like_any_caller():
    class Deny:
        def allow(self, key):
            return False

    client, downstream = _client(rate_limiter=Deny())
    r = client.post("/mcp", headers={"Authorization": f"Bearer {DELEGATED}"}, json={})
    assert r.status_code == 429
    assert downstream.last is None


def _reentry(user=DELEGATED_USER, key=SIGNING_KEY):
    """What the MCP sends back on a tool call: the identity this edge signed onto the /mcp hop."""
    return identity_token.signed_headers(key, user)[identity_token.HEADER]


def test_a_delegation_bearer_is_refused_on_rest_routes_called_directly():
    """A worker that takes its token out of its own config and calls REST routes itself is refused:
    the token's audience is the MCP, and what a worker may do is what the MCP's tools do."""
    client, downstream = _client()
    routes = [("GET", "/meetings"), ("DELETE", "/meetings/1"), ("POST", "/bots"),
              ("POST", "/meetings/1/share"), ("POST", "/bots/google_meet/abc/speak"),
              ("GET", "/user/webhook")]
    for method, path in routes:
        r = client.request(method, path, headers={"X-API-Key": DELEGATED}, json={})
        assert r.status_code == 403, (method, path, r.status_code)
        assert r.json() == {"detail": "a worker's delegation token is accepted on /mcp only"}
    assert downstream.last is None


def test_the_mcp_re_entry_resolves_the_same_bearer_on_rest_routes():
    """The MCP's tools call back into the edge with the caller's bearer and the identity the edge
    signed onto the /mcp hop; that hop is admitted and acts as the person the worker acts for."""
    client, downstream = _client()
    r = client.get("/meetings", headers={"X-API-Key": DELEGATED,
                                         "X-Vexa-Internal-Mcp-Identity": _reentry()})
    assert r.status_code == 200
    fwd = downstream.last["headers"]
    claims = identity_token.verify(VERIFY_KEY, fwd[identity_token.HEADER])
    assert claims["sub"] == "42" and claims["delegation"]["regime"] == "autonomous"
    # the marker is an authority header: it never travels past the edge
    assert "x-vexa-internal-mcp-identity" not in fwd


def test_a_valid_re_entry_is_refused_on_a_route_the_mcp_does_not_call_back():
    """Re-entry proves the MCP is acting on an `/mcp` request this edge admitted — not that the
    route is one an MCP tool calls. A route whose row does not say `"mcp_reentry": true` refuses
    the worker's bearer even with a valid re-entry identity, before any forward."""
    client, downstream = _client()
    routes = [("PATCH", "/meetings/1"), ("POST", "/meetings/1/share"),
              ("DELETE", "/meetings/google_meet/abc-defg-hij"),
              ("POST", "/transcripts/by-id/1/share"), ("GET", "/user/webhook"),
              ("PUT", "/user/webhook"), ("DELETE", "/recordings/1"), ("POST", "/meetings")]
    for method, path in routes:
        r = client.request(method, path, json={}, headers={"X-API-Key": DELEGATED,
                                                           "X-Vexa-Internal-Mcp-Identity": _reentry()})
        assert r.status_code == 403, (method, path, r.status_code)
        # SAID FOR WHAT IT IS: the MCP is calling, so a tool calls this
        # route and this edge's manifest does not list it — an edge older than the service that
        # published the tool. Still refused, before any forward; the words say what to do.
        detail = r.json()["detail"]
        assert detail["reason"] == "route_not_listed_for_tools", (method, path, detail)
        assert "gateway" in detail["message"] and path in detail["message"]
    assert downstream.last is None


def test_a_valid_re_entry_is_admitted_on_the_routes_the_mcp_declares_it_calls_back():
    client, downstream = _client()
    routes = [("POST", "/bots"), ("GET", "/bots/status"), ("DELETE", "/bots/google_meet/abc-defg-hij"),
              ("GET", "/transcripts/google_meet/abc-defg-hij"), ("GET", "/transcripts/by-id/1"),
              ("POST", "/meetings/1/annotate"), ("GET", "/recordings/5"),
              ("GET", "/meetings/1"), ("DELETE", "/meetings/1"),
              ("GET", "/meetings/google_meet/abc-defg-hij/participants"),
              ("GET", "/user/settings"), ("PUT", "/user/workspace-regime")]
    for method, path in routes:
        r = client.request(method, path, json={}, headers={"X-API-Key": DELEGATED,
                                                           "X-Vexa-Internal-Mcp-Identity": _reentry()})
        assert r.status_code == 200, (method, path, r.status_code)
        claims = identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])
        assert claims["sub"] == "42" and claims["delegation"]["regime"] == "autonomous"


def test_a_re_entry_marker_must_be_the_edges_own_signature_for_the_same_delegation():
    client, downstream = _client()
    other_key = identity_token.generate_signing_key()
    person_own = {k: v for k, v in DELEGATED_USER.items() if k != "delegation"}
    wider = {**DELEGATED_USER, "delegation": {"regime": "human", "workspaces": "*"}}
    someone_else = {**DELEGATED_USER, "user_id": 43}
    for marker in (_reentry(key=other_key), _reentry(user=person_own), _reentry(user=wider),
                   _reentry(user=someone_else), "v1.forged.token", ""):
        r = client.get("/meetings", headers={"X-API-Key": DELEGATED,
                                             "X-Vexa-Internal-Mcp-Identity": marker})
        assert r.status_code == 403, marker
    expired = identity_token.sign(SIGNING_KEY, identity_token.claims_from_validation(DELEGATED_USER),
                                  now=1_000_000)
    r = client.get("/meetings", headers={"X-API-Key": DELEGATED,
                                         "X-Vexa-Internal-Mcp-Identity": expired})
    assert r.status_code == 403
    assert downstream.last is None


def test_without_a_signing_key_there_is_no_re_entry():
    downstream = FakeDownstream()
    app = create_app(FakeAuthorizer(user=DELEGATED_USER, valid_key=DELEGATED), downstream, FakeRedis())
    r = TestClient(app).get("/meetings", headers={"X-API-Key": DELEGATED,
                                                  "X-Vexa-Internal-Mcp-Identity": _reentry()})
    assert r.status_code == 403
    assert downstream.last is None


def test_a_person_s_own_key_needs_no_marker_and_ignores_one():
    client, downstream = _client(user={"user_id": 7, "scopes": ["bot", "tx"], "max_concurrent": 3},
                                 key=VALID_KEY)
    r = client.get("/meetings", headers={"X-API-Key": VALID_KEY,
                                         "X-Vexa-Internal-Mcp-Identity": "anything"})
    assert r.status_code == 200
    assert "x-vexa-internal-mcp-identity" not in downstream.last["headers"]


def test_a_vxd_bearer_is_held_to_the_mcp_door_even_if_identity_answers_without_a_delegation():
    """The prefix alone marks the token's audience, so an identity answer that lost the ceiling
    cannot turn a worker's token into a person's key."""
    client, downstream = _client(user={"user_id": 42, "scopes": ["bot", "tx"], "max_concurrent": 3})
    assert client.get("/meetings", headers={"X-API-Key": DELEGATED}).status_code == 403
    assert client.post("/mcp", headers={"Authorization": f"Bearer {DELEGATED}"}, json={}).status_code == 200


def test_a_delegation_bearer_opens_no_identity_read_and_no_socket():
    client, _ = _client()
    assert client.get("/auth/me", headers={"X-API-Key": DELEGATED}).status_code == 403
    with client.websocket_connect("/ws", headers={"X-API-Key": DELEGATED}) as ws:
        assert ws.receive_json() == {"type": "error", "error": "invalid_api_key"}


def test_the_mcp_of_the_version_before_is_told_that_a_persons_key_has_nothing_to_mark():
    """During an upgrade an older MCP server asks this row before it hands out a tool's answer, and again
    with the labels it found. A person's own key has no session to mark, whatever the labels are."""
    client, downstream = _client(user={"user_id": 7, "scopes": ["bot", "tx"], "max_concurrent": 3},
                                 key=VALID_KEY)
    for sources in ([], ["unlabelled"], ["mail"]):
        r = client.post("/internal/mcp/taint", headers={"X-API-Key": VALID_KEY}, json={"sources": sources})
        assert (r.status_code, r.json()) == (200, {"marked": False, "state": "none"})
    assert downstream.last is None


def test_a_worker_is_never_told_that_its_session_was_marked():
    """Nothing is marked here, so a delegation is refused, on the MCP's signed re-entry too, and the older
    MCP server withholds the answer."""
    client, downstream = _client()
    for headers in ({}, {"X-Vexa-Internal-Mcp-Identity": _reentry()}):
        r = client.post("/internal/mcp/taint", headers={"X-API-Key": DELEGATED, **headers},
                        json={"sources": ["unlabelled"]})
        assert r.status_code == 403
        assert "marked" not in r.json()
    # The token's prefix is enough, even when identity's answer lost the delegation.
    bare, _ = _client(user={"user_id": 42, "scopes": ["bot", "tx"], "max_concurrent": 3})
    assert bare.post("/internal/mcp/taint", headers={"X-API-Key": DELEGATED}, json={}).status_code == 403
    assert downstream.last is None


def test_the_mark_row_refuses_a_caller_without_a_valid_key():
    client, _ = _client(user={"user_id": 7, "scopes": ["bot"], "max_concurrent": 3}, key=VALID_KEY)
    assert client.post("/internal/mcp/taint", json={}).status_code == 401
    assert client.post("/internal/mcp/taint", headers={"X-API-Key": "vxa_unknown"}, json={}).status_code == 401


def test_api_key_mcp_traffic_reaches_the_same_server():
    client, downstream = _client(user={"user_id": 7, "scopes": ["bot", "tx"], "max_concurrent": 3},
                                 key=VALID_KEY)
    assert client.post("/mcp", headers={"X-API-Key": VALID_KEY}, json={}).status_code == 200
    assert downstream.last["url"] == "http://mcp:8010/mcp"


def test_create_app_has_no_second_mcp_upstream():
    import inspect

    assert "agent_mcp_url" not in inspect.signature(create_app).parameters


def test_a_row_that_says_delegation_is_the_only_rest_door_of_its_domain(forwarding):
    """A row with `"delegation": true` admits a worker's token; its neighbours do not."""
    downstream = FakeDownstream()
    client = TestClient(forwarding(downstream, FakeAuthorizer(user=DELEGATED_USER, valid_key=DELEGATED),
                                   identity_key=SIGNING_KEY))
    r = client.post("/account/report", headers={"X-API-Key": DELEGATED}, json={"what_happened": "x"})
    assert r.status_code == 200
    assert downstream.last["url"] == "http://account-api/api/report"
    assert identity_token.verify(VERIFY_KEY, downstream.last["headers"][identity_token.HEADER])["sub"] == "42"
    for method, path in (("GET", "/account/report"), ("POST", "/account/report/x"),
                         ("POST", "/account/reports"), ("DELETE", "/account/report")):
        assert client.request(method, path, headers={"X-API-Key": DELEGATED}).status_code == 403, path


def test_auth_me_says_whether_the_key_is_the_instance_admins():
    """The MCP edge asks this before it spends the deployment's operator key on an `auth: admin`
    tool; the answer is identity's own, and anything but a literal true is no."""
    for answered, said in ((True, True), (False, False), (None, False), ("true", False)):
        user = {"user_id": 1, "scopes": ["bot", "tx"], "max_concurrent": 3}
        if answered is not None:
            user["is_admin"] = answered
        client, _ = _client(user=user, key=VALID_KEY)
        assert client.get("/auth/me", headers={"X-API-Key": VALID_KEY}).json()["is_admin"] is said


def test_a_worker_is_the_admin_only_for_an_admin_person_in_the_loop_and_only_on_re_entry():
    """Flow authoring from the governance chat: the MCP asks `/auth/me` with the worker's token on
    its re-entry. The answer is admin only when identity names the person the admin AND the
    signed regime is `human`; an unwatched run of the admin, or a human run of anyone else, is not."""
    def me(regime, person_is_admin, marker=True):
        user = {**DELEGATED_USER, "delegation": {"regime": regime, "workspaces": "*" if regime == "human"
                                                 else ["ws_1"]}, "person_is_admin": person_is_admin}
        client, _ = _client(user=user)
        headers = {"X-API-Key": DELEGATED}
        if marker:
            headers["X-Vexa-Internal-Mcp-Identity"] = _reentry(user=user)
        return client.get("/auth/me", headers=headers)

    assert me("human", True).json()["is_admin"] is True
    assert me("autonomous", True).json()["is_admin"] is False
    assert me("human", False).json()["is_admin"] is False
    assert me("human", None).json()["is_admin"] is False
    assert me("human", True, marker=False).status_code == 403


def test_auth_me_says_whether_the_key_is_the_admin_account_and_nothing_else_is():
    """The deployment's dedicated admin account (identity.v1 `admin_account`) — the only identity that
    writes `_global`, and the only one the MCP spends the operator key for on flows authoring. The
    instance admin is NOT it: `is_admin` true says nothing about `admin_account`. Anything but a
    literal true is no, so an older identity that never sends the field fails closed."""
    for answered, said in ((True, True), (False, False), (None, False), ("true", False)):
        user = {"user_id": 1, "scopes": ["legacy"], "max_concurrent": 0, "is_admin": True}
        if answered is not None:
            user["admin_account"] = answered
        client, _ = _client(user=user, key=VALID_KEY)
        body = client.get("/auth/me", headers={"X-API-Key": VALID_KEY}).json()
        assert body["admin_account"] is said and body["is_admin"] is True


def test_a_worker_is_the_admin_account_only_for_that_accounts_person_in_the_loop():
    def me(regime, person_admin_account):
        user = {**DELEGATED_USER, "delegation": {"regime": regime, "workspaces": "*" if regime == "human"
                                                 else ["ws_1"]}, "person_is_admin": True,
                "admin_account": False, "person_admin_account": person_admin_account}
        client, _ = _client(user=user)
        return client.get("/auth/me", headers={"X-API-Key": DELEGATED,
                                               "X-Vexa-Internal-Mcp-Identity": _reentry(user=user)})

    assert me("human", True).json()["admin_account"] is True
    assert me("autonomous", True).json()["admin_account"] is False
    assert me("human", False).json()["admin_account"] is False      # the instance admin's worker
    assert me("human", None).json()["admin_account"] is False


def test_a_shared_turn_is_signed_as_shared_and_stated_to_the_service():
    """ADR-0048: the ceiling of a turn other people read carries `shared`, signed, so the service
    behind the MCP's re-entry can refuse a person-wide read; re-entry still matches."""
    shared = {**DELEGATED_USER, "delegation": {"regime": "human", "workspaces": ["ws_1"], "shared": True}}
    client, downstream = _client(user=shared)
    r = client.post("/mcp", headers={"Authorization": f"Bearer {DELEGATED}"}, json={})
    assert r.status_code == 200
    fwd = downstream.last
    claims = identity_token.verify(VERIFY_KEY, fwd["headers"][identity_token.HEADER])
    assert claims["delegation"]["shared"] is True
    assert fwd["headers"]["x-user-delegation-shared"] == "1"
    assert identity_token.is_shared(fwd["headers"])
    # Re-entry on a row declared `shared: allow` (one meeting's transcript) is forwarded, signed
    # shared; a person-wide row (`/meetings`, `shared: refuse`) is refused at this edge.
    r = client.get("/transcripts/google_meet/abc-defg-hij",
                   headers={"X-API-Key": DELEGATED, "X-Vexa-Internal-Mcp-Identity": _reentry(shared)})
    assert r.status_code == 200
    assert downstream.last["headers"]["x-user-delegation-shared"] == "1"
    r = client.get("/meetings", headers={"X-API-Key": DELEGATED,
                                         "X-Vexa-Internal-Mcp-Identity": _reentry(shared)})
    assert r.status_code == 403 and r.json()["detail"]["reason"] == "shared_conversation"


def test_a_granted_routine_is_signed_with_its_grants_and_stated_to_the_service():
    """A routine's autonomous turn carries the verbs its person granted it, signed, so
    the service behind the MCP's re-entry can let exactly those through; re-entry still matches."""
    granted = {**DELEGATED_USER, "delegation": {"regime": "autonomous", "workspaces": ["ws_1"],
                                                "grants": ["bot.request"], "flow": "user:42/x"}}
    client, downstream = _client(user=granted)
    r = client.post("/mcp", headers={"Authorization": f"Bearer {DELEGATED}"}, json={})
    assert r.status_code == 200
    fwd = downstream.last
    claims = identity_token.verify(VERIFY_KEY, fwd["headers"][identity_token.HEADER])
    assert claims["delegation"]["grants"] == ["bot.request"]
    assert fwd["headers"]["x-user-delegation-grants"] == "bot.request"
    assert identity_token.granted(fwd["headers"], "bot.request")
    assert not identity_token.refuses(fwd["headers"], "bot.request")
    assert identity_token.refuses(fwd["headers"], "bot.stop")
    r = client.get("/meetings", headers={"X-API-Key": DELEGATED,
                                         "X-Vexa-Internal-Mcp-Identity": _reentry(granted)})
    assert r.status_code == 200
    assert downstream.last["headers"]["x-user-delegation-flow"] == "user:42/x"
