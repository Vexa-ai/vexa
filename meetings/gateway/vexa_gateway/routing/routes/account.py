"""``/account/*``: a hosted deployment's account page, forwarded to its web app.

The rows, and the prefix they are forwarded onto, are in ``account/routes.v1.json``; this module names none of
them. The web app reads the person from the signed identity alone: the caller's key and cookie are not forwarded,
and the signature names this one upstream. No row admits a worker's token or a shared caller. Where the web app
is not named, none of these routes exists and a request answers 404.
"""
from __future__ import annotations

from typing import Callable

from fastapi import FastAPI, Request

from vexa_gateway.forward import Forwarder
from vexa_gateway.route_table import Assembly, ManifestError
from vexa_gateway.route_table.manifest import CATCH_ALL, params_of
from vexa_gateway.routing.paths import forwarded_param, forwarded_target_error, tail_path

DOMAIN = "account"


def register(app: FastAPI, forwarder: Forwarder, table: Assembly, account_url: str) -> None:
    """Register one route per row the account manifest declares; its catch-all, if it has one, comes last."""
    if DOMAIN not in table.forwards:
        raise ManifestError(f"{DOMAIN} is fronted wholesale but its routes.v1.json declares no forward")
    edge, upstream = table.forwards[DOMAIN]
    rows = sorted(row for row, owner in table.owner_of.items() if owner == DOMAIN)
    for method, path in rows:
        if not path.endswith(CATCH_ALL):
            send = forwarder.event_stream if (method, path) in table.stream else forwarder.buffered
            _forward_row(app, send, method, path, f"{account_url}{upstream}{path[len(edge):]}")
    methods = [method for method, path in rows if path.endswith(CATCH_ALL)]
    if methods:
        _forward_tail(app, forwarder, methods, edge, f"{account_url}{upstream}")


def _forward_row(app: FastAPI, send: Callable, method: str, path: str, target: str) -> None:
    """One row: each ``{name}`` is filled with what the caller sent, as one opaque segment."""
    async def forward_literal(request: Request):
        refusal = forwarded_target_error(request)
        if refusal is not None:
            return refusal
        url = target
        for name in params_of(path):
            segment, refusal = forwarded_param(str(request.path_params.get(name, "")), request)
            if refusal is not None:
                return refusal
            url = url.replace("{" + name + "}", segment, 1)
        return await send(method, url, request)

    app.add_api_route(path, forward_literal, methods=[method])


def _forward_tail(app: FastAPI, forwarder: Forwarder, methods: list, edge: str, target: str) -> None:
    """The catch-all: whatever follows the prefix, each segment encoded again."""
    async def forward_tail(path: str, request: Request):
        tail, refusal = tail_path(path, request)
        if refusal is not None:
            return refusal
        return await forwarder.buffered(request.method, f"{target}{tail}", request)

    app.add_api_route(edge + CATCH_ALL, forward_tail, methods=methods)
