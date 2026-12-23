"""The meeting and account verbs this service serves as thin forwards with the caller's credential.

  * meetings — native tools: `get_meeting`, `get_meeting_participants` and `delete_meeting`;
  * identity — manifest rows bound from admin-api's own OpenAPI: `settings`, `workspace_regime`.
"""
from __future__ import annotations

import json
import pathlib

import httpx
from fastapi.testclient import TestClient

from vexa_mcp import create_app

REPO = pathlib.Path(__file__).resolve().parents[4]


# ── meetings: native tools ──────────────────────────────────────────────────────────────────────

def test_get_meeting_reads_exactly_one_row_by_its_db_id(client, gateway, auth):
    r = client.get("/meeting", params={"meeting_db_id": 4242}, headers=auth)
    assert r.status_code == 200
    hop = gateway.requests[-1]
    assert (hop.method, hop.url.path) == ("GET", "/meetings/4242")


def test_get_meeting_without_an_id_is_refused_before_any_hop(client, gateway, auth):
    before = len(gateway.requests)
    r = client.get("/meeting", headers=auth)
    assert r.status_code == 422
    assert len(gateway.requests) == before


def test_get_meeting_participants_addresses_the_room(client, gateway, auth):
    r = client.get("/meeting-participants",
                   params={"platform": "teams", "native_meeting_id": "9300000000021"}, headers=auth)
    assert r.status_code == 200
    hop = gateway.requests[-1]
    assert (hop.method, hop.url.path) == ("GET", "/meetings/teams/9300000000021/participants")


def test_get_meeting_participants_defaults_to_google_meet(client, gateway, auth):
    client.get("/meeting-participants", params={"native_meeting_id": "abc-defg-hij"}, headers=auth)
    assert gateway.requests[-1].url.path == "/meetings/google_meet/abc-defg-hij/participants"


def test_get_meeting_participants_refuses_an_unknown_platform(client, gateway, auth):
    before = len(gateway.requests)
    r = client.get("/meeting-participants",
                   params={"platform": "webex", "native_meeting_id": "x"}, headers=auth)
    assert r.status_code == 422
    assert len(gateway.requests) == before


# ── meetings: delete_meeting ─────────────────────────────────────────────────────────────────────
# Destructive, so it carries the speaking gate twice over: a required `asked_by_a_human` the model
# must set deliberately, and meeting-api's own `require_person` on the route, which refuses a worker
# dispatched without a person (regime not `human`) — that refusal is passed through unchanged.

def test_delete_meeting_deletes_exactly_one_row_by_its_db_id(client, gateway, auth):
    gateway.routes[("DELETE", "/meetings/4242")] = (204, None)
    r = client.request("DELETE", "/meeting", params={"meeting_db_id": 4242, "asked_by_a_human": True},
                       headers=auth)
    assert r.status_code == 200, r.text
    hop = gateway.requests[-1]
    assert (hop.method, hop.url.path) == ("DELETE", "/meetings/4242")
    assert r.json()["deleted"] is True and r.json()["meeting_db_id"] == 4242


def test_delete_meeting_is_refused_unless_a_human_asked(client, gateway, auth):
    before = len(gateway.requests)
    for gate in ({}, {"asked_by_a_human": False}):
        r = client.request("DELETE", "/meeting", params={"meeting_db_id": 4242, **gate}, headers=auth)
        assert r.status_code == 422, gate
    assert len(gateway.requests) == before


def test_delete_meeting_without_an_id_is_refused_before_any_hop(client, gateway, auth):
    before = len(gateway.requests)
    r = client.request("DELETE", "/meeting", params={"asked_by_a_human": True}, headers=auth)
    assert r.status_code == 422
    assert len(gateway.requests) == before


def test_delete_meeting_passes_the_unwatched_worker_refusal_through(client, gateway, auth):
    refusal = {"code": "person_required", "reason": "needs a person in the loop"}
    gateway.routes[("DELETE", "/meetings/7")] = (403, {"detail": refusal})
    r = client.request("DELETE", "/meeting", params={"meeting_db_id": 7, "asked_by_a_human": True},
                       headers=auth)
    assert r.status_code == 403
    assert r.json()["detail"] == refusal


# ── identity: the person's settings and workspace regime ───

IDENTITY_PKG = REPO / "meetings" / "identity" / "src" / "admin_api"
IDENTITY_MANIFEST = json.loads((IDENTITY_PKG / "mcp.tools.v1.json").read_text())
IDENTITY_OPENAPI = json.loads((IDENTITY_PKG / "mcp.tools.v1.openapi.json").read_text())


def _assembled_with_identity(upstream):
    def discovery(request):
        if str(request.url) == "http://identity/.well-known/mcp-tools.json":
            return httpx.Response(200, json=IDENTITY_MANIFEST)
        if str(request.url) == "http://identity/openapi.json":
            return httpx.Response(200, json=IDENTITY_OPENAPI)
        return httpx.Response(404)
    return create_app("http://gateway.test", transport=httpx.MockTransport(upstream),
                      assembly_env={"ADMIN_API_URL": "http://identity"},
                      assembly_transport=httpx.MockTransport(discovery))


def test_identity_serves_the_settings_and_regime_tools():
    app = _assembled_with_identity(lambda r: httpx.Response(200, json={}))
    names = {t.name for t in app.state.mcp.tools}
    assert {"settings", "settings_set", "workspace_regime", "workspace_regime_set"} <= names


def test_settings_set_forwards_to_the_user_door_as_the_caller():
    seen = []

    def upstream(request):
        seen.append(request)
        return httpx.Response(200, json={"changed": {"mail_minutes": False}})
    r = TestClient(_assembled_with_identity(upstream)).put(
        "/tools/settings_set", json={"setting": "mail_minutes", "value": "off"},
        headers={"x-api-key": "fixture-user-key"})
    assert r.status_code == 200, r.text
    assert (seen[-1].method, str(seen[-1].url)) == ("PUT", "http://gateway.test/user/settings")
    assert seen[-1].headers["x-api-key"] == "fixture-user-key"
    assert json.loads(seen[-1].content) == {"setting": "mail_minutes", "value": "off"}
