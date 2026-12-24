"""Request screening (fastapi-guard) on the one door the internet reaches, on or off.

Off unless VEXA_CONNECTIONS_SCREEN names the policy file (the image carries it at
/app/guard.v1.json); off, nothing is imported or mounted and every answer is as before.
On, a request to /hooks/ (the only path the edge forwards here,
shared/deploy/helm/charts/brain/templates/edge.yaml) passes fastapi-guard before anything else; every other
route is reached only by brain-api with a signed request and is not screened. The policy
is fastapi-guard's own config, kept out of this folder. Its own log lines carry headers and the
request line, so the policy turns them off and a refusal is logged here as a typed line
without a value, like every other refusal.
"""
from __future__ import annotations

import inspect
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from starlette.types import ASGIApp, Receive, Scope, Send

from ..obs import log_event

if TYPE_CHECKING:
    from guard import GuardRequest, SecurityConfig

ENV = "VEXA_CONNECTIONS_SCREEN"
DOOR = "/hooks/"


def refused(request: GuardRequest, payload: dict[str, Any]) -> None:
    fields = {"check": payload.get("check_name"), "status": payload.get("status_code"),
              "route": DOOR + "{hook}"}
    log_event("screen_refused", level="warning", fields=fields)


class Door:
    """fastapi-guard on DOOR only; everything else goes straight to the app."""

    def __init__(self, app: ASGIApp, *, config: SecurityConfig) -> None:
        from guard import PureASGISecurityMiddleware
        self.app = app
        self.screened = PureASGISecurityMiddleware(app, config=config)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        on = scope["type"] == "http" and str(scope.get("path", "")).startswith(DOOR)
        await (self.screened if on else self.app)(scope, receive, send)


def mount(app: FastAPI, env: Mapping[str, str]) -> bool:
    path = (env.get(ENV) or "").strip()
    if not path:
        return False
    from guard import SecurityConfig
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError("the policy is not a JSON object")
    unknown = sorted(set(raw) - set(inspect.signature(SecurityConfig).parameters))
    if unknown:
        raise ValueError(f"unknown fields: {unknown}")
    app.add_middleware(Door, config=SecurityConfig(**raw, on_block=refused))
    return True
