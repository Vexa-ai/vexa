"""route_scopes — the edge's scopes, checked again on the route a request matched.

The gateway checks a key's scopes against the meetings rows (`meetings/meeting-api/routes.v1.json`) and
signs them onto the hop. meeting-api checks them again against the route the request MATCHED, from
the same rows: a hop that landed on a route other than the one the edge checked is refused by the
route it landed on. A signed identity on a route no row reaches is refused outright; the internal
tier is not a key and is not checked here. A request that names nobody is refused, but on the open routes.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vexa_meeting_api import create_app
from vexa_meeting_api.doors.inbound import identity_token
from vexa_meeting_api.doors.inbound import route_scopes
from vexa_meeting_api.doors.inbound.route_scopes import INSUFFICIENT_SCOPE, ROUTE_SCOPES, ScopeTableError, scopes_by_route
from doubles.places import REPO, SERVICE

KEY = identity_token.generate_signing_key()
INTERNAL = "route-scopes-internal-secret"
MANIFEST = json.loads((SERVICE / "routes.v1.json").read_text())
_VALUES = {"platform": "google_meet", "native_meeting_id": "abc-defg-hij", "meeting_id": "1",
           "recording_id": "1", "media_file_id": "1", "calendar_id": "work-1",
           "session_id": "0123456789abcdef0123456789abcdef",
           "account_id": "fedcba9876543210fedcba9876543210", "path:path": "vnc.html"}
#: Rows the edge declares whose meeting-api route does not exist yet (api.v1 known gaps): the hop
#: answers 404 and no scope is read. Held exactly, so a row that loses its route is noticed.
_KNOWN_UNSERVED: set[tuple[str, str]] = set()


@pytest.fixture
def client():
    return TestClient(create_app(open_callbacks=True, identity_key=KEY.public_key(),
                                 internal_secret=INTERNAL))


def _signed(scopes, sub: str = "7") -> dict:
    return {identity_token.HEADER: identity_token.sign(
        KEY, {"sub": sub, "scopes": list(scopes), "limits": 3})}


def _concrete(template: str) -> str:
    for name, value in _VALUES.items():
        template = template.replace("{" + name + "}", value)
    return template


def _served(app) -> set:
    def walk(routes):
        out = set()
        for r in routes:
            if getattr(r, "include_context", None) is not None:
                out |= walk(r.original_router.routes)
            elif getattr(r, "path", None) and getattr(r, "methods", None):
                out |= {(m, r.path) for m in r.methods}
        return out
    return walk(app.routes)


def _scope_refused(r) -> bool:
    return r.status_code == 403 and r.json().get("detail") == INSUFFICIENT_SCOPE


# ── the table is the manifest ────────────────────────────────────────────────────────────────────

def test_the_table_is_read_from_the_meetings_manifest():
    assert ROUTE_SCOPES == scopes_by_route(MANIFEST)
    # One key does everything its owner may do (#1922): every row takes bot or tx.
    assert set(ROUTE_SCOPES.values()) == {frozenset({"bot", "tx"})}
    assert ROUTE_SCOPES[("POST", "/bots")] == {"bot", "tx"}
    assert ROUTE_SCOPES[("GET", "/meetings")] == {"bot", "tx"}
    # An alias row reaches the route its `upstream` names, with its own scopes.
    assert ROUTE_SCOPES[("POST", "/meetings/{meeting_id}/share")] == {"bot", "tx"}
    assert ROUTE_SCOPES[("GET", "/webhooks/deliveries")] == {"bot", "tx"}
    assert ("GET", "/user/webhook/deliveries") not in ROUTE_SCOPES


def test_every_row_reaches_a_route_this_app_serves_except_the_known_gaps():
    served = _served(create_app())
    unserved = {k for k in ROUTE_SCOPES if k not in served}
    assert unserved == _KNOWN_UNSERVED


@pytest.mark.parametrize("doc", [
    {**MANIFEST, "domain": "agent"},
    {**MANIFEST, "contract": "routes.v2"},
    {**MANIFEST, "routes": []},
    {**MANIFEST, "routes": [{"method": "GET", "path": "/meetings", "scopes": []}]},
    {**MANIFEST, "routes": [{"method": "GET", "path": "meetings", "scopes": ["tx"]}]},
    {**MANIFEST, "routes": ["GET /meetings"]},
])
def test_a_manifest_this_service_cannot_read_as_a_table_refuses_to_boot(doc):
    with pytest.raises(ScopeTableError):
        scopes_by_route(doc)


# ── the check ────────────────────────────────────────────────────────────────────────────────────

_CHECKED = sorted(k for k in ROUTE_SCOPES if k not in _KNOWN_UNSERVED)


@pytest.mark.parametrize("method,template", _CHECKED)
def test_a_key_without_the_route_s_scope_is_refused(client, method, template):
    """Generated over every route a row reaches: a signed identity holding only scopes the route
    does not take is refused here, whatever the edge decided."""
    others = {"bot", "tx", "browser"} - ROUTE_SCOPES[(method, template)]
    r = client.request(method, _concrete(template), headers=_signed(others or ["browser"]), json={})
    assert _scope_refused(r), (method, template, r.status_code, r.text[:200])


@pytest.mark.parametrize("scope", ["bot", "tx"])
@pytest.mark.parametrize("method,template", _CHECKED)
def test_a_key_with_the_route_s_scope_passes_the_check(client, method, template, scope):
    r = client.request(method, _concrete(template), headers=_signed([scope]), json={})
    assert not _scope_refused(r), (method, template, r.status_code, r.text[:200])


def test_a_browser_key_that_reached_the_bot_spawn_route_is_refused_and_nothing_is_spawned(client):
    """A `browser`-only key (neither bot nor tx) whose request arrived at `POST /bots` is refused
    before the route runs."""
    r = client.post("/bots", headers=_signed(["browser"]),
                    json={"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
    assert _scope_refused(r)
    listing = client.get("/bots", headers=_signed(["bot"]))
    assert listing.status_code == 200
    assert "abc-defg-hij" not in listing.text


def test_a_browser_key_that_reached_a_meeting_record_route_is_refused(client):
    assert _scope_refused(client.get("/meetings", headers=_signed(["browser"])))
    assert _scope_refused(client.post("/meetings", headers=_signed(["browser"]), json={}))


def test_a_bot_key_reaches_the_meeting_record_and_transcript_routes(client):
    assert client.get("/meetings", headers=_signed(["bot"])).status_code == 200
    assert not _scope_refused(client.get("/transcripts/by-id/1", headers=_signed(["bot"])))


@pytest.mark.parametrize("method,path", [
    ("POST", "/meetings/google_meet/abc-defg-hij/docs"),
    ("DELETE", "/meetings/google_meet/abc-defg-hij/docs"),
    ("POST", "/internal/recordings/upload"),
    ("POST", "/bots/internal/callback/lifecycle"),
    ("POST", "/runtime/callback"),
])
def test_a_signed_identity_on_a_route_no_row_reaches_is_refused(client, method, path):
    """Deny by default: the edge forwards a signed identity only along its rows (and its own `/ws`
    hop), so one anywhere else did not come from a row the edge checked."""
    assert _scope_refused(client.request(method, path, headers=_signed(["bot", "tx"]), json={}))


@pytest.mark.parametrize("old_setting", [None, "legacy", "strict"])
@pytest.mark.parametrize("scopes", [["browser"]])
def test_the_edge_s_subscribe_hop_refuses_a_key_that_may_not_read_transcripts(client, scopes, monkeypatch,
                                                                               old_setting):
    """`/ws` subscribing opens a meeting's live transcript: the hop takes the transcript read's
    scopes (["bot","tx"], #1922), as the gateway's socket does before it asks (R6-9), so only a
    browser-only key is refused; `VEXA_WS_SCOPE_MODE` is not read."""
    if old_setting:
        monkeypatch.setenv("VEXA_WS_SCOPE_MODE", old_setting)
    r = client.post("/ws/authorize-subscribe", headers=_signed(scopes),
                    json={"meetings": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}]})
    assert _scope_refused(r), r.text


def test_the_subscribe_hop_still_decides_by_ownership_for_a_bot_only_key():
    """Ownership is the boundary: a `{bot}` key gets its own meeting and not another's."""
    from vexa_meeting_api.outputs.transcripts.fakes import InMemoryTranscriptStore

    store = InMemoryTranscriptStore()
    store.seed_meeting(user_id=7, platform="google_meet", native_meeting_id="abc-defg-hij", meeting_id=42)
    store.seed_meeting(user_id=8, platform="google_meet", native_meeting_id="xyz-wxyz-xyz", meeting_id=43)
    c = TestClient(create_app(transcript_store=store, open_callbacks=True, identity_key=KEY.public_key(),
                              internal_secret=INTERNAL))
    r = c.post("/ws/authorize-subscribe", headers=_signed(["bot"], sub="7"),
               json={"meetings": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"},
                                  {"platform": "google_meet", "native_meeting_id": "xyz-wxyz-xyz"}]})
    assert r.status_code == 200, r.text
    assert [a["meeting_id"] for a in r.json()["authorized"]] == ["42"]
    assert len(r.json()["errors"]) == 1


@pytest.mark.parametrize("scopes", [["tx"], ["bot"], ["bot", "browser"]])
def test_the_edge_s_subscribe_hop_takes_a_bot_or_tx_key(client, scopes):
    r = client.post("/ws/authorize-subscribe", headers=_signed(scopes),
                    json={"meetings": [{"platform": "google_meet", "native_meeting_id": "abc-defg-hij"}]})
    assert not _scope_refused(r), r.text


def test_the_internal_tier_is_not_a_key_and_is_not_checked(client):
    r = client.get("/meetings", headers={"X-Internal-Secret": INTERNAL, "X-User-Id": "7"})
    assert r.status_code == 200, r.text


def test_an_unsigned_callback_is_not_checked(client):
    r = client.post("/bots/internal/callback/lifecycle", json={})
    assert not _scope_refused(r)


def test_the_check_runs_without_the_identity_door_only_on_a_signed_header():
    """The in-process harness has no door: a request with no signed identity is not checked."""
    c = TestClient(create_app())
    assert not _scope_refused(c.get("/meetings", headers={"X-User-Id": "7"}))


# ── nobody ───────────────────────────────────────────────────────────────────────────────────────

_SERVED = sorted(set(route_scopes.served_routes(create_app().routes)))


def _call(client, method, template):
    path = _concrete(template)
    for name in ("session_uid", "check_id", "user_id"):
        path = path.replace("{" + name + "}", "1")
    return client.request(method, path, json={})


@pytest.mark.parametrize("method,template", [k for k in _SERVED if k not in route_scopes.OPEN_ROUTES])
def test_a_request_that_names_nobody_is_refused(client, method, template):
    r = _call(client, method, template)
    assert (r.status_code, r.json()["detail"]) == (401, route_scopes.NO_IDENTITY)


@pytest.mark.parametrize("method,template", [
    k for k in _SERVED if k in route_scopes.OPEN_ROUTES and not k[1].endswith(("/vnc", "/stream"))])
def test_an_open_route_answers_for_itself(client, method, template):
    """The service's own pages answer; every other open route asks for its caller's credential."""
    r = _call(client, method, template)
    assert route_scopes.NO_IDENTITY not in r.text
    if template.startswith("/internal/"):
        assert r.status_code in (401, 403, 404, 409, 422), (template, r.status_code, r.text[:200])


def test_the_open_routes_are_these():
    """One more here is one more door without a user: it needs a reason in `OPEN_ROUTES`."""
    assert len(route_scopes.OPEN_ROUTES) == 28
    assert route_scopes.OPEN_ROUTES <= set(_SERVED)


def test_the_internal_secret_alone_names_nobody(client):
    r = client.get("/meetings", headers={"X-Internal-Secret": INTERNAL})
    assert r.status_code == 401


def test_a_route_in_no_list_stops_the_start():
    app = create_app()

    @app.get("/new-door")
    async def new_door():
        return {}

    with pytest.raises(ScopeTableError, match="GET /new-door"):
        route_scopes.require_every_route_listed(app)


def test_the_image_carries_the_manifest_where_this_module_reads_it():
    """meeting-api's image puts `/app/meetings/meeting-api/routes.v1.json` beside the sealed contracts this
    package reads by walking up from its own file."""
    root = REPO
    dockerfile = (root / "meetings/meeting-api/Dockerfile").read_text()
    assert "COPY meetings/meeting-api/routes.v1.json" in dockerfile
    assert "./meetings/meeting-api/routes.v1.json" in dockerfile
    assert route_scopes.MANIFEST == Path("meetings") / "meeting-api" / "routes.v1.json"
