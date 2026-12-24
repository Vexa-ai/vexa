"""The route table: which scopes each route requires.

Every route is a row ``(method, route template)`` in one service's ``routes.v1.json``, and ``manifest.py``
assembles the rows. A route with no row is denied. This module publishes the table of a build that fronts
every service it carries, finds the row a request matched, and lists the routes an app serves without a row.

Every scoped row declares ``["bot", "tx"]``, so the two are one capability: a key holding either sends bots
and reads what its user owns or sees through a workspace. Two rows take ``bot`` alone: ``PUT`` and ``DELETE
/user/participant-audio``. Ownership is checked by the service behind the
row. ``browser`` grants no route here: a key holding only it can ask ``GET /auth/me`` and nothing else.
"""
from __future__ import annotations

from typing import Dict, FrozenSet, List, Optional

from fastapi import FastAPI, Request
from fastapi.routing import APIRoute

from vexa_gateway.route_table import manifest
from vexa_gateway.route_table.manifest import RouteKey

#: Every service whose routes this gateway always carries. ``create_app`` refuses to start when one of them
#: has no manifest; importing the package only publishes a smaller table.
SERVICES: FrozenSet[str] = frozenset({"gateway", "meetings", "identity", "mcp"})
_ASSEMBLED = manifest.load_carried(SERVICES)

#: The services this build carries a manifest for.
CARRIED_DOMAINS: FrozenSet[str] = frozenset(_ASSEMBLED.domains)

#: The scopes each row requires; holding any one of them admits the key.
ROUTE_SCOPES: Dict[RouteKey, FrozenSet[str]] = dict(_ASSEMBLED.scopes)

#: Rows that require no scope, declared so that "no row" can mean "denied": the gateway's own rows, and
#: Identity's ``POST /connect``, whose body carries the credential.
UNSCOPED_ROUTES: FrozenSet[RouteKey] = frozenset(_ASSEMBLED.unscoped)


def route_key(request: Request) -> Optional[RouteKey]:
    """The row this request matched.

    The matched template, not the request's path, so ``/user/calendars/{calendar_id}`` is one row and not a
    prefix that also covers whatever route is added beside it.
    """
    path = getattr(request.scope.get("route"), "path", None)
    return (request.method.upper(), path) if path else None


def required_scopes(request: Request, table: Optional[Dict[RouteKey, FrozenSet[str]]] = None
                    ) -> Optional[FrozenSet[str]]:
    """The scopes the matched row declares, or ``None`` when no row declares it. ``None`` means deny."""
    key = route_key(request)
    return (ROUTE_SCOPES if table is None else table).get(key) if key else None


def undeclared_routes(app: FastAPI, table=None, unscoped=None) -> List[RouteKey]:
    """Every route registered on ``app`` that neither table declares.

    Websockets are not counted: they are no manifest rows, and each authorizes itself. Nor are FastAPI's own
    documentation pages.
    """
    table = ROUTE_SCOPES if table is None else table
    unscoped = UNSCOPED_ROUTES if unscoped is None else unscoped
    return [(method, route.path)
            for route in app.routes if isinstance(route, APIRoute)
            for method in sorted(route.methods or ())
            if method != "HEAD" and (method, route.path) not in table and (method, route.path) not in unscoped]
