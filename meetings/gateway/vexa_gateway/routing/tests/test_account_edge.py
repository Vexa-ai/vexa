"""The hosted ACCOUNT door (meetings/gateway/account/routes.v1.json; the account page of a hosted deployment): fronted under /account/* only where the deployment names ACCOUNT_API_URL, forwarded onto the
webapp's /api/internal/gateway/account/* with the gateway's signed identity of the caller; never for a
delegated or shared caller."""
import json
from pathlib import Path

from fastapi.routing import APIRoute
from starlette.testclient import TestClient

from vexa_gateway import create_app, undeclared_routes
from vexa_gateway.admission import identity_token
from vexa_gateway.route_table import manifest as routes_manifest
from conftest import SIGNING_KEY, VALID_KEY, VALID_USER, VERIFY_KEY, FakeAuthorizer, FakeDownstream, FakeRedis

WEBAPP = "http://webapp.example:3000"
ROWS = {("GET", "/account/balance"), ("GET", "/account/billing-state"), ("GET", "/account/history"),
        ("GET", "/account/usage"), ("GET", "/account/spend-cap"), ("POST", "/account/checkout-url"),
        ("GET", "/account/api-keys"), ("GET", "/account/bot-balance"), ("GET", "/account/history-csv")}
# Never on the door: writes that move money later, and minting or revoking keys.
NOT_ROWS = {("PUT", "/account/spend-cap"), ("PUT", "/account/topup-settings"), ("POST", "/account/api-keys"),
            ("DELETE", "/account/api-keys/{key_id}"), ("POST", "/account/plan-url")}
AUTH = {"x-api-key": VALID_KEY}
MANIFEST = next(p for p in Path(__file__).resolve().parents if (p / "meetings/gateway/account/routes.v1.json").exists()) / "meetings/gateway/account/routes.v1.json"


def _registered(app):
    return {(m, r.path) for r in app.routes if isinstance(r, APIRoute) for m in (r.methods or ()) if m != "HEAD"}


def test_without_the_webapp_the_edge_serves_no_account_route():
    app = create_app(FakeAuthorizer(), FakeDownstream(), FakeRedis(), account_api_url="")
    assert _registered(app) & ROWS == set()
    assert TestClient(app).get("/account/balance", headers=AUTH).status_code == 404


def test_every_row_is_a_persons_own_bot_or_tx_row_with_no_delegation_and_no_shared_caller():
    rows = json.loads(MANIFEST.read_text())["routes"]
    assert {(r["method"], r["path"]) for r in rows} == ROWS
    for r in rows:
        assert r["scopes"] == ["bot", "tx"] and r["shared"] == "refuse"
        assert "delegation" not in r and "mcp_reentry" not in r and "upstream" not in r
        assert "{path:path}" not in r["path"]


def test_with_the_webapp_each_row_reaches_its_internal_path_with_the_signed_identity():
    down = FakeDownstream(body={"ok": True})
    app = create_app(FakeAuthorizer(), down, FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY)
    assert ROWS <= _registered(app)
    present = routes_manifest.load({"gateway", "meetings", "identity", "mcp", "account"})
    assert undeclared_routes(app, present.scopes, present.unscoped) == []
    client = TestClient(app)
    for method, path in sorted(ROWS):
        url = path
        r = client.request(method, url, headers=AUTH, json=None if method in ("GET", "DELETE") else {})
        assert r.status_code == 200, (method, path, r.status_code)
        want = WEBAPP + "/api/internal/gateway/account/" + url[len("/account/"):]
        assert down.last["url"].split("?")[0] == want, (down.last["url"], want)
        claims = identity_token.verify(VERIFY_KEY, down.last["headers"]["x-vexa-identity"])
        assert claims["sub"] == str(VALID_USER["user_id"]) and "delegation" not in claims
        assert claims["aud"] == "account"
        assert "x-api-key" not in down.last["headers"] and "cookie" not in down.last["headers"]


def test_no_money_write_and_no_key_mint_or_revoke_is_on_the_door():
    app = create_app(FakeAuthorizer(), FakeDownstream(body={}), FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY)
    assert _registered(app) & NOT_ROWS == set()
    client = TestClient(app)
    assert client.put("/account/topup-settings", headers=AUTH, json={}).status_code in (404, 405)
    assert client.put("/account/spend-cap", headers=AUTH, json={}).status_code in (404, 405)
    assert client.post("/account/api-keys", headers=AUTH, json={}).status_code in (404, 405)
    assert client.delete("/account/api-keys/17", headers=AUTH).status_code in (404, 405)


def test_other_upstreams_get_no_audience():
    down = FakeDownstream(body={})
    client = TestClient(create_app(FakeAuthorizer(), down, FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY))
    client.get("/bots/status", headers=AUTH)
    assert "aud" not in identity_token.verify(VERIFY_KEY, down.last["headers"]["x-vexa-identity"])


def test_no_key_no_forward_and_unknown_or_traversing_paths_refused():
    down = FakeDownstream(body={})
    client = TestClient(create_app(FakeAuthorizer(), down, FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY))
    assert client.get("/account/balance").status_code == 401
    assert client.get("/account/balance", headers={"x-api-key": "nope"}).status_code in (401, 403)
    assert client.get("/account/admin", headers=AUTH).status_code == 404
    assert client.post("/account/refund", headers=AUTH, json={}).status_code == 404
    for bad in ("/account/api-keys/..", "/account/api-keys/%2e%2e", "/account/api-keys/a%2Fb"):
        assert client.delete(bad, headers=AUTH).status_code in (400, 404, 405), bad


def test_a_forged_identity_from_the_caller_never_reaches_the_webapp():
    down = FakeDownstream(body={})
    client = TestClient(create_app(FakeAuthorizer(), down, FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY))
    client.get("/account/balance", headers={**AUTH, "x-vexa-identity": "v1.forged.forged", "x-user-id": "1"})
    fwd = down.last["headers"]
    assert fwd.get("x-user-id") == str(VALID_USER["user_id"])
    assert identity_token.verify(VERIFY_KEY, fwd["x-vexa-identity"])["sub"] == str(VALID_USER["user_id"])


def test_a_delegated_caller_is_refused_at_the_edge():
    user = {**VALID_USER, "delegation": {"regime": "flow", "workspaces": "*"}}
    down = FakeDownstream(body={})
    client = TestClient(create_app(FakeAuthorizer(user=user), down, FakeRedis(), account_api_url=WEBAPP, identity_key=SIGNING_KEY))
    r = client.get("/account/balance", headers=AUTH)
    assert r.status_code in (401, 403), r.status_code
