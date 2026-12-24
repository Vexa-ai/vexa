"""The routes of the signed-in person for a Grant they wrote: its consent started, an account of theirs put behind it, and the test door."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..calls.request import _UUID
from ..google import brain_gmail as g


def connect_router(broker, connect, sign_in=None, grants=None, door=None) -> APIRouter:
    """POST /api/broker-grants/{gid}/authorize: the signed-in person (role human, via brain-api's
    connect door) starts the consent of a Grant they wrote. 503 when connect is not configured.
    A Grant on a vouched Connection with a sign-in block starts there (sign_in.py); any other Grant starts Gmail's own consent
    (gmail_connect.py), as before."""
    router = APIRouter()

    @router.post("/api/broker-grants/{gid}/authorize")
    def authorize(gid: str, request: Request):
        who = broker.identity(request, {"human"})
        return _authorize(gid, who)

    def _authorize(gid, who):
        if connect is None and sign_in is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            if sign_in is not None and grants is not None:
                grant, _ = grants.fetch(gid) if isinstance(gid, str) and _UUID.fullmatch(gid) else (None, [])
                if isinstance(grant, dict) and sign_in.handles((grant.get("body") or {}).get("connection")):
                    return sign_in.start(gid, who)
            if connect is None:
                raise g.Refused("undeclared_connection")
            return connect.authorize(gid, who)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot be connected", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/broker-grants/{gid}/e2e")
    async def e2e_ask(gid: str, request: Request):
        """the core's test door, as the test person (role human): that person's meetings Grant gets a production test account's
        key (e2e/account.py). 503 when this deployment has none configured."""
        who = broker.identity(request, {"human"})
        e2e = getattr(door, "e2e", None) if door is not None else None
        if e2e is None:
            return JSONResponse({"detail": "No end-to-end test accounts here", "reason": "e2e_off"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        try:
            return e2e.start(gid, who, body)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot get a test account", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/connections/{account}/grant")
    async def account_grant(account: str, request: Request):
        """{grant: <id>}: the person's Grant on a Connection keyed by their own accounts, made active (Door.activate_account_grant)"""
        who = broker.identity(request, {"human"})
        if door is None or door.connect is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        gid = body.get("grant") if isinstance(body, dict) and set(body) == {"grant"} else None
        try:
            return door.activate_account_grant(gid, account, who)
        except g.Refused as e:
            return JSONResponse({"detail": "This grant cannot be made active", "reason": e.reason}, 409)
        except g.Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    return router
