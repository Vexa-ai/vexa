"""gate:contract-conformance — the brain's broker serves credential-broker.v1 minus the deleted routes.

Both directions: every route the app registers is in `x-routes` (or is broker.v1's, the brain's
own door), and every `x-routes` entry is registered unless it is one of the deleted routes
(every send or hand-out route nothing owns); each served route refuses every
role the contract does not grant it; every request golden of a served route is accepted by its
model; and the responses the routes actually return conform to their response shape.
"""
import hashlib
import hmac
import json
import time

import jsonschema
import pytest
from fastapi.routing import APIRoute

from conftest import CONTRACT, golden, schema, OWNER
from vexa_broker import models
from vexa_broker.bots import PATHS as BOT_PATHS
from vexa_broker.bots import bodies as bot_bodies
from test_route_table import DELETED

SCHEMA = schema()
ROUTES = SCHEMA["x-routes"]
CID = "0123456789abcdef0123456789abcdef"
MODELS = {
    "SetupRequest": models.SetupBody,
    "AuthorizeRequest": models.AuthorizeBody,
    "CalendarChangesRequest": models.CalendarChangesBody,
    "SensorGrantRequest": models.SensorGrantBody,
    "HookCreateRequest": models.HookCreateBody,
    "HookEventsRequest": models.HookEventsBody,
    "BotAccountRequest": bot_bodies.BotAccountBody,
    "DefaultCredentialRequest": bot_bodies.DefaultCredentialBody,
    "LiveKitServerRequest": bot_bodies.LiveKitServerBody,
}
#: The request shapes of the deleted routes: their goldens stay in the shared contract.
DELETED_SHAPES = {"PrepareRequest", "CustomSecretRequest", "OAuthApplicationRequest", "AccountReadRequest",
                  "GmailDraftRequest", "GmailDraftUpdateRequest", "CalendarEventRequest", "CustomCallRequest",
                  "GitSecretRequest", "MailCredentialRequest", "SignalsModelKeyRequest"}
#: served only where the caller is a service of the operator's own (own_caller/)
OWN_CALLER = {("GET", "/api/auth/callback/google")}
#: broker.v1 (brain/shared/contracts/broker), served beside credential-broker.v1.
BROKER_V1 = {("POST", "/request"), ("POST", "/stream"), ("POST", "/bytes"), ("POST", "/api/broker-grants/{gid}/authorize"),
             ("POST", "/api/broker-grants/{gid}/key"),
             ("POST", "/api/connections/{account}/grant")}
#: held-connections.v1 (contracts/held-connections.v1, held/door.py), served beside both.
HELD = {("POST", "/held/list"), ("POST", "/held/secret"), ("POST", "/held/state"), ("POST", "/held/ticket"), ("POST", "/held/redeem")}
#: services a person connects themself (connect/own_key.py): the page's two routes and the core's signed one
OWN = {("POST", "/api/own/{rid}/view"), ("POST", "/api/own/{rid}/connect"), ("POST", "/own"),
       ("POST", "/api/own/callback"), ("POST", "/api/own/{rid}/disconnect")}      # connect/own_app.py
#: the bot-account door (bots/)
BOTS = {("POST", p) for p in BOT_PATHS}
#: the core's test door, for the operator's end-to-end test person (e2e/account.py)
E2E = {("POST", "/api/broker-grants/{gid}/e2e")}


def conforms(shape, data):
    jsonschema.validate(data, {"$ref": f"#/$defs/{shape}", **{k: v for k, v in SCHEMA.items() if k != "x-routes"}})


def served_routes(routes, prefix=""):
    """Every route a request can reach. FastAPI keeps an included router as one placeholder in
    `app.routes` (its routes resolve at match time), so the placeholder is opened here; reading
    `app.routes` alone would find no connection routes and test nothing."""
    out = []
    for r in routes:
        inc = getattr(r, "include_context", None)
        if inc is not None:
            out.extend(served_routes(r.original_router.routes, prefix + (getattr(inc, "prefix", "") or "")))
        elif isinstance(r, APIRoute):
            out.extend((m, prefix + r.path) for m in r.methods)
    return out


def test_registered_routes_equal_the_contract_minus_the_deleted(client):
    served = set(served_routes(client.app.routes))
    assert len(served) == len(served_routes(client.app.routes))      # no route registered twice
    declared = {(r["method"], r["path"]) for r in ROUTES}
    assert served - declared == BROKER_V1 | HELD | OWN | E2E
    assert declared - served == set(DELETED) | OWN_CALLER | BOTS      # mounted only with their key (test_bots_door.py)


SERVED_ROUTES = [r for r in ROUTES if r["roles"] and (r["method"], r["path"]) not in set(DELETED) | OWN_CALLER | BOTS]


@pytest.mark.parametrize("route", SERVED_ROUTES, ids=lambda r: r["method"] + " " + r["path"])
def test_each_route_refuses_roles_it_does_not_grant(signed, route):
    path = route["path"].replace("{cid}", CID)
    body = {} if route["method"] == "POST" else None
    for role in {"agent", "human", "sensors"} - set(route["roles"]):
        r = signed(role, route["method"], path, body, actor="2")
        assert r.status_code in (403, 422), (role, r.status_code)
        if r.status_code == 422:      # body validation runs first; with a valid body it is still 403
            assert route.get("request")


@pytest.mark.parametrize("name", sorted(p.name for p in (CONTRACT / "golden").glob("*Request.*.json")))
def test_request_goldens_are_accepted_by_the_route_models(name):
    shape = name.split(".")[0]
    assert shape in MODELS or shape in DELETED_SHAPES, shape
    if shape in MODELS:
        MODELS[shape].model_validate(golden(name))


def test_responses_conform(signed, connection, ready, store, client, broker):
    conforms("Health", client.get("/health").json())
    conforms("Readiness", client.get("/ready").json())
    r = signed("agent", "POST", "/api/setup", {"provider": "acme_cal", "label": "Calendar"})
    conforms("ConnectionState", r.json())
    cid = r.json()["connection_id"]
    conforms("ConnectionList", signed("agent", "GET", "/api/connections").json())
    conforms("AuthorizeResponse", signed("human", "POST", f"/api/connections/{cid}/authorize").json())
    store.put(cid, {"owner": OWNER, "value": {"access_token": "t", "expires_at": 9e12, "scope": ""}})
    ready(cid)
    conforms("ConnectionList", signed("agent", "GET", "/api/connections").json())
    conforms("ConnectionState", signed("human", "POST", f"/api/connections/{cid}/disconnect").json())
    conforms("ConnectionState", signed("human", "POST", f"/api/connections/{cid}/delete").json())
    hook = signed("human", "POST", "/api/hooks", golden("HookCreateRequest.vexa-generated.json"))
    conforms("HookCreateResponse", hook.json())
    conforms("HookCreateResponse", signed("agent", "POST", "/api/hooks", golden("HookCreateRequest.stripe.json")).json())
    hook_id, secret = hook.json()["hook_id"], hook.json()["secret"]
    event = json.dumps({"event_id": "evt_1", "event_type": "meeting.completed"}).encode()
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(secret.encode(), f"{ts}.".encode() + event, hashlib.sha256).hexdigest()
    accepted = client.post(f"/hooks/{hook_id}", content=event,
                           headers={"X-Webhook-Signature": sig, "X-Webhook-Timestamp": ts})
    conforms("HookAccepted", accepted.json())
    conforms("Error", client.post(f"/hooks/{hook_id}", content=event).json())
    conforms("HookEventsResponse", signed("sensors", "POST", "/api/internal/sensor/hook-events",
                                          {"owner": OWNER, "hook_id": hook_id}, actor=OWNER).json())
    conforms("HookListResponse", signed("sensors", "POST", "/api/internal/sensor/hook-list",
                                        {"owner": OWNER}, actor=OWNER).json())
    conforms("HookCreateResponse", signed("human", "POST", f"/api/hooks/{hook_id}/revoke").json())
    refused = signed("human", "GET", "/api/connections", at=1)
    conforms("Error", refused.json())
