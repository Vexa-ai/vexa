"""Every person-facing meeting-api route has a row in meetings/meeting-api/routes.v1.json, so the gateway forwards it.

A route served with no routes.v1 row and no gateway route answers 404 at the edge. The gateway's own suite already holds every
routes.v1 row to a gateway route (meetings/gateway/vexa_gateway/routing/tests/test_meeting_paths.py); this test closes the other half: a
route meeting-api serves to people must have a row. Routes that are meeting-api's own (callbacks, internal, health, docs) are
skipped by prefix; the few person-facing ones not at the edge today are listed by name, each with why, so a new one cannot slip in.
"""
from __future__ import annotations

import json
import pathlib
import re

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "meeting_api"
ROUTES_V1 = pathlib.Path(__file__).resolve().parents[1] / "routes.v1.json"
DECORATOR = re.compile(r"@(?:router|app)\.(get|post|put|patch|delete)\(\s*\"([^\"]+)\"")
#: meeting-api's own routes, never at the edge: callbacks from bots and the runtime, internal calls, health and docs.
OWN = ("/internal", "/bots/internal", "/health", "/ready", "/metrics", "/runtime/", "/.well-known", "/docs", "/openapi", "/redoc")
#: person-facing routes not forwarded by the gateway today (pre-existing). Adding a route here is a decision:
#: say why it must not be reachable at the edge.
NOT_AT_EDGE = {
    ("POST", "/ws/authorize-subscribe"): "the gateway itself calls it to authorize a /ws subscription; never a person",
    ("POST", "/meetings/calendar-sync"): "pre-existing: not forwarded at the edge",
    ("POST", "/meetings/{platform}/{native_meeting_id}/docs"): "pre-existing: not forwarded at the edge",
    ("DELETE", "/meetings/{platform}/{native_meeting_id}/docs"): "pre-existing: not forwarded at the edge",
}


def _rows():
    doc = json.loads(ROUTES_V1.read_text())
    rows = doc.get("routes") or doc.get("rows") or []
    out = {(r["method"], r["path"]) for r in rows}
    out |= {(r["method"], r["upstream"]) for r in rows if r.get("upstream")}
    return out


def _served():
    found = {}
    for f in sorted(SRC.rglob("*.py")):
        for m in DECORATOR.finditer(f.read_text()):
            found.setdefault((m.group(1).upper(), m.group(2)), str(f.relative_to(SRC)))
    return found


def test_every_person_facing_route_has_a_routes_v1_row():
    rows, served = _rows(), _served()
    assert served, "no route decorators found: the scan is broken"
    missing = sorted((k, where) for k, where in served.items()
                     if k not in rows and k not in NOT_AT_EDGE and not k[1].startswith(OWN))
    assert not missing, ("meeting-api serves routes the gateway does not forward (add a row to meetings/meeting-api/routes.v1.json "
                         "and the gateway route, or list it in NOT_AT_EDGE with why): %s" % missing)


def test_the_not_at_edge_list_names_only_real_routes_without_rows():
    rows, served = _rows(), _served()
    stale = sorted(k for k in NOT_AT_EDGE if k not in served or k in rows)
    assert not stale, "NOT_AT_EDGE lists a route that is gone or now has a row; remove it: %s" % stale


def test_the_default_bot_account_route_reaches_the_edge():
    assert ("PUT", "/bot-accounts/{account_id}/default") in _rows()
