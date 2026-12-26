"""The gateway's own rows. They forward nothing.

``/health`` is the load balancer's probe, ``/status`` the public word on maintenance, ``/version`` the running
release; none of them takes a key. ``/auth/me`` tells a key what it is. ``/internal/mcp/taint`` answers the
MCP server of the version before.
"""
from __future__ import annotations

import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from vexa_gateway.admission import Admission, is_delegated
from vexa_gateway.admission.delegation import (delegated_route_response, reported_admin, reported_admin_account,
                                               shared_route_response)
from vexa_gateway.routing.maintenance import MaintenanceCache, status_body


def register(app: FastAPI, admission: Admission, maintenance: MaintenanceCache) -> None:
    """Register the gateway's own rows."""

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "gateway"}

    # Answered from memory: Redis is read at most once in a while, and never waited on for long.
    @app.get("/status")
    async def status():
        state, record = await maintenance.snapshot()
        return JSONResponse(status_body(state, record, maintenance.updated_at),
                            headers={"Cache-Control": "max-age=15"})

    # The deployment names its release; one that does not is answered "unknown", never a constant.
    @app.get("/version")
    async def version():
        release = os.getenv("VEXA_VERSION", "").strip()
        return JSONResponse(
            {"service": "gateway",
             "version": re.sub(r"^v(?=\d)", "", release) or "unknown",
             "revision": os.getenv("VEXA_REVISION", "").strip() or "unknown"},
            headers={"Cache-Control": "no-store"})

    # A worker's delegation token is answered only when the MCP itself calls back.
    @app.get("/auth/me")
    async def auth_me(request: Request):
        api_key = request.headers.get("x-api-key")
        user, refusal = await admission.resolve(api_key)
        if refusal is not None:
            return refusal
        delegated = is_delegated(api_key, user)
        if delegated and not admission.admits_mcp_reentry(request, user):
            return delegated_route_response()
        if delegated and admission.refuses_shared(request, user):
            return shared_route_response()
        admission.bind_to_trace(user)
        return {
            "user_id": user["user_id"],
            "email": user.get("email", ""),
            "scopes": user.get("scopes", []),
            "max_concurrent": user.get("max_concurrent"),
            "is_admin": reported_admin(user, delegated=delegated),
            "admin_account": reported_admin_account(user, delegated=delegated),
        }

    # Kept for an MCP server of the version before, during an upgrade or a way back; it goes with 0.16.
    # That server withholds a tool's answer until this row says that a person's own key has nothing to mark.
    @app.post("/internal/mcp/taint", include_in_schema=False)
    async def mcp_taint(request: Request):
        api_key = request.headers.get("x-api-key")
        user, refusal = await admission.resolve(api_key)
        if refusal is not None:
            return refusal
        if is_delegated(api_key, user):   # nothing is marked here, so a worker is never told that it was
            return delegated_route_response()
        return {"marked": False, "state": "none"}
