"""route_scopes.py — the key scopes each meeting-api route needs, read from the edge's own table.

The gateway checks a key's scopes against the meetings domain's rows (`meetings/meeting-api/routes.v1.json`)
and forwards each row to its own path on meeting-api, or to the `upstream` the row names. The signed
identity it stamps on the hop (gateway-identity.v1) carries the key's scopes as `x-user-scopes`. This
module checks them a second time, here, against the route the request actually MATCHED — so a hop
that reached a route other than the one the edge checked is refused by the route it landed on.

THE TABLE IS THE MANIFEST, not a copy of it. A meeting-api route needs the union of the scopes of the
rows that reach it: `POST /meetings/{meeting_id}/share` is reached by its own row and by the
`/transcripts/by-id/{meeting_id}/share` alias. Adding a row, or moving one, changes both ends at once.
Every scoped row is ["bot","tx"] (#1922: one key does everything its owner may do), so in practice
this gate refuses only a browser-only key; ownership and workspace checks in the routes are the
boundary between users.

WHOSE SCOPES. A request carrying the gateway's signed identity (`x-vexa-identity`, verified by
`identity_token.IdentityGuard` before any route runs). The internal tier (`X-Internal-Secret`) is a
service, not a key: it names a person and no scopes.

NOBODY. A request that names no person is refused with 401, except on `OPEN_ROUTES`. That list is
short and written out, so a new route is closed until someone opens it, and
`require_every_route_listed` stops the start on a route that is in no list.

DENY BY DEFAULT. A signed identity on a route that no row reaches is refused, apart from the edge's
own hops (`EDGE_HOPS`), which carry the identity without being a row and are held to the row whose
data they serve.

The rule is the edge's: a key passes when it holds ANY of the route's scopes
(`gateway/app.py _authorize`), and is refused with the edge's body when it holds none.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, FrozenSet, Iterable, Iterator, Optional, Tuple

from fastapi import Depends, FastAPI, HTTPException
from starlette.requests import HTTPConnection

from vexa_meeting_api.doors.inbound import identity_token

RouteKey = Tuple[str, str]

#: `meetings/meeting-api/routes.v1.json` in the repository; `meetings/meeting-api/routes.v1.json` under `/app` in the
#: meeting-api image (its Dockerfile COPYs it beside the sealed contracts this package reads the
#: same way), found by walking up from this file.
MANIFEST = Path("meetings") / "meeting-api" / "routes.v1.json"

#: Calls the gateway makes ITSELF with a signed identity, which are not routes it serves, each held
#: to the row whose data it serves: the `/ws` subscribe (`adapters.authorize_subscribe`) opens a
#: meeting's live transcript, so it takes the transcript read's scopes (["bot","tx"], like every row;
#: which meetings a key may subscribe to is decided by ownership) — the rule the gateway's socket
#: applies before it asks (`gateway/multiplex.py`).
#: The browser session's live-view socket (keyed ``GET``, the upgrade a websocket is — see
#: ``_matched``) is the gateway's own relay, authenticated like ``/ws`` and not a row; it serves the
#: session the GET row reads, so it takes that row's scopes.
EDGE_HOPS: Dict[RouteKey, RouteKey] = {
    ("POST", "/ws/authorize-subscribe"): ("GET", "/transcripts/{platform}/{native_meeting_id}"),
    ("GET", "/bot-accounts/sessions/{session_id}/vnc"): ("GET", "/bot-accounts/sessions/{session_id}"),
}

#: Routes the internal tier calls for the person it names; no row reaches them.
INTERNAL_ROUTES: FrozenSet[RouteKey] = frozenset({
    ("POST", "/meetings/calendar-sync"),
    ("POST", "/meetings/{platform}/{native_meeting_id}/docs"),
    ("DELETE", "/meetings/{platform}/{native_meeting_id}/docs"),
})

#: The only routes that answer a request naming nobody.
OPEN_ROUTES: FrozenSet[RouteKey] = frozenset({
    # no meeting data in the answer
    ("GET", "/health"),
    ("GET", "/ready"),
    ("GET", "/metrics"),
    ("GET", "/.well-known/mcp-tools.json"),
    ("GET", "/openapi.json"),
    ("GET", "/docs"),
    ("GET", "/docs/oauth2-redirect"),
    ("GET", "/redoc"),
    # the caller is a bot, a browser workload or the runtime, and proves it with a credential of its own
    ("POST", "/bots/internal/callback/lifecycle"),
    ("POST", "/bots/internal/hot/launch"),
    ("POST", "/runtime/callback"),
    ("POST", "/internal/recordings/upload"),
    ("POST", "/internal/recordings/signal/settle"),
    ("POST", "/internal/recordings/hls"),
    ("POST", "/internal/join-evidence/screenshot"),
    ("GET", "/internal/browser-session/{session_uid}"),
    ("PUT", "/internal/browser-session/{session_uid}"),
    ("PUT", "/internal/bot-accounts/sessions/{session_id}/profile"),
    ("POST", "/internal/bot-accounts/checks/{check_id}"),
    ("GET", "/internal/browser-session-check/{check_id}"),
    # identity, erasing the account its path names; the route asks for the internal secret
    ("POST", "/internal/users/{user_id}/erase"),
    # a guest of a call, who proves it with the link's secret or their seat (meeting/calls/router.py)
    ("POST", "/calls/{room}/look"),
    ("POST", "/calls/{room}/guest"),
    ("POST", "/calls/{room}/choice"),
    # sockets: the route itself refuses, with the close code its client knows
    ("GET", "/bot-accounts/sessions/{session_id}/vnc"),
    ("GET", "/voice-notes/{native_meeting_id}/stream"),
    # a declared Jitsi server, which proves itself with its own secret (platforms/jitsi_bridge)
    ("GET", "/jitsi-bridge/{server_id}/stream"),
    ("GET", "/jitsi-bridge/{server_id}/names"),
})

NO_IDENTITY = "This endpoint needs a signed identity"

#: The answer the edge gives a key without the route's scope (`gateway/app.py`), so a client reads
#: one refusal whichever side refused it.
INSUFFICIENT_SCOPE = "Insufficient scope for this endpoint"


class ScopeTableError(Exception):
    """A meetings manifest this service must not boot with."""


def _find(rel: Path) -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / rel
        if candidate.is_file():
            return candidate
    raise ScopeTableError(f"the meetings route manifest is not found by path: {rel}")


def scopes_by_route(doc: dict) -> Dict[RouteKey, FrozenSet[str]]:
    """meeting-api `(method, route template)` -> the scopes of every row that reaches it."""
    if doc.get("contract") != "routes.v1" or doc.get("domain") != "meetings":
        raise ScopeTableError("the meetings route manifest is not a routes.v1 meetings manifest")
    rows = doc.get("routes")
    if not isinstance(rows, list) or not rows:
        raise ScopeTableError("the meetings route manifest declares no routes")
    out: Dict[RouteKey, set] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ScopeTableError(f"a routes row must be an object (got {row!r})")
        method = str(row.get("method") or "").upper()
        target = row.get("upstream", row.get("path"))
        scopes = row.get("scopes")
        if not method or not isinstance(target, str) or not target.startswith("/"):
            raise ScopeTableError(f"a routes row names no route: {row!r}")
        if scopes == [] and (method, target) in OPEN_ROUTES:
            continue    # keyless at the edge, and written out as open here: the two lists agree
        if not isinstance(scopes, list) or not scopes or not all(isinstance(s, str) for s in scopes):
            # Any other unscoped row would read as "any key" — refuse it rather than guess.
            raise ScopeTableError(f"{method} {row.get('path')} declares no scopes")
        out.setdefault((method, target), set()).update(scopes)
    return {k: frozenset(v) for k, v in out.items()}


def load(path: Optional[Path] = None) -> Dict[RouteKey, FrozenSet[str]]:
    p = path or _find(MANIFEST)
    try:
        doc = json.loads(p.read_text())
    except (OSError, ValueError) as e:
        raise ScopeTableError(f"{p} is not readable: {e}") from e
    return scopes_by_route(doc)


ROUTE_SCOPES: Dict[RouteKey, FrozenSet[str]] = load()


def _matched(request: HTTPConnection) -> Optional[RouteKey]:
    path = getattr(request.scope.get("route"), "path", None)
    # A WebSocket is the upgrade of a GET, and its row is declared as one (routes.v1 has no WS verb).
    method = "GET" if request.scope.get("type") == "websocket" else request.method.upper()
    return (method, path) if path else None


def _refuse() -> HTTPException:
    return HTTPException(status_code=403, detail=INSUFFICIENT_SCOPE)


def scope_gate(request: HTTPConnection) -> None:
    """Whether the request may reach the route it matched.

    Signed by the gateway: 403 when its key holds none of the route's scopes, or no row reaches the
    route. Not signed: it passes on `OPEN_ROUTES`, or when it names a person, which `IdentityGuard`
    has by then allowed only to the internal tier. Any other is 401."""
    key = _matched(request)
    if identity_token.HEADER not in request.headers:
        if key not in OPEN_ROUTES and not (request.headers.get("x-user-id") or "").strip():
            raise HTTPException(status_code=401, detail=NO_IDENTITY)
        return
    if key is None:
        raise _refuse()  # a matched route that cannot be read is treated as undeclared
    required = ROUTE_SCOPES.get(EDGE_HOPS.get(key, key))
    if required is None:
        raise _refuse()
    held = {s.strip() for s in (request.headers.get("x-user-scopes") or "").split(",") if s.strip()}
    if not held & required:
        raise _refuse()


def served_routes(routes: Iterable) -> Iterator[RouteKey]:
    """`(method, route template)` of every route in `routes` and in the routers they include."""
    for route in routes:
        if hasattr(route, "original_router"):
            yield from served_routes(route.original_router.routes)
        elif getattr(route, "path", None):
            for method in getattr(route, "methods", None) or {"GET"}:
                if method != "HEAD":
                    yield method, route.path


def require_every_route_listed(app: FastAPI) -> None:
    """ScopeTableError naming each route of `app` that is in no list: no row of the manifest reaches
    it, and it is neither an edge hop, an internal route nor an open one."""
    listed = {*ROUTE_SCOPES, *EDGE_HOPS, *INTERNAL_ROUTES, *OPEN_ROUTES}
    unlisted = sorted(set(served_routes(app.routes)) - listed)
    if unlisted:
        raise ScopeTableError("say who may call each of these routes (route_scopes.py): "
                              + ", ".join(" ".join(key) for key in unlisted))


#: The dependency `create_app` installs on the whole app.
SCOPE_GATE = Depends(scope_gate)
