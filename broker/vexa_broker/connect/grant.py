"""The routes of the signed-in person for a Grant they wrote: its consent started, an account of theirs put behind it, and the test door."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from ..connections.grants import Failed, Refused


def connect_router(broker, door=None) -> APIRouter:
    """POST /api/broker-grants/{gid}/authorize: the signed-in person (role human, via brain-api's
    connect door) starts the sign-in of a Grant they wrote, on a vouched Connection with a sign-in block (sign_in.py).
    On any other Connection there is nothing to start: refused. 503 when the door is not configured."""
    router = APIRouter()
    sign_in = getattr(door, "sign_in", None)

    @router.post("/api/broker-grants/{gid}/authorize")
    def authorize(gid: str, request: Request):
        who = broker.identity(request, {"human"})
        if sign_in is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            return sign_in.start(gid, who)
        except Refused as e:
            return JSONResponse({"detail": "This grant cannot be connected", "reason": e.reason}, 409)
        except Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/broker-grants/{gid}/key")
    async def own_key(gid: str, request: Request):
        """{key}: a key the person made at the service, in place of its sign-in (sign_in.py: with_key). Never answered"""
        who = broker.identity(request, {"human"})
        if sign_in is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        key = body.get("key") if isinstance(body, dict) and set(body) == {"key"} else None
        try:
            return await run_in_threadpool(sign_in.with_key, gid, who, key)
        except Refused as e:
            return JSONResponse({"detail": "This grant cannot be connected", "reason": e.reason}, 409)
        except Failed as e:
            return JSONResponse({"detail": "Try again later", "reason": e.reason}, 503)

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
        except Refused as e:
            return JSONResponse({"detail": "This grant cannot get a test account", "reason": e.reason}, 409)
        except Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    @router.post("/api/connections/{account}/grant")
    async def account_grant(account: str, request: Request):
        """{grant: <id>}: the person's Grant on a Connection keyed by their own accounts, made active (Door.activate_account_grant)"""
        who = broker.identity(request, {"human"})
        if door is None or door.writer is None:
            return JSONResponse({"detail": "No request door configured"}, 503)
        try:
            body = await request.json()
        except ValueError:
            body = None
        gid = body.get("grant") if isinstance(body, dict) and set(body) == {"grant"} else None
        try:
            return door.activate_account_grant(gid, account, who)
        except Refused as e:
            return JSONResponse({"detail": "This grant cannot be made active", "reason": e.reason}, 409)
        except Failed:
            return JSONResponse({"detail": "Try again later", "reason": "core_unavailable"}, 503)

    return router
