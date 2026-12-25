"""The routes of a call's people. `POST /bots` starts a call; these are what follows.

Three take no key, because a guest has none: `look` and `guest` ask for the link's secret, `choice` for the seat.
The secret and the seat come in the body, so neither is written into an address or an access log.
"""
from __future__ import annotations

from typing import Any, Awaitable, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response

from vexa_meeting_api.doors.inbound.caller import resolve_user_id
from vexa_meeting_api.doors.inbound.regime import require_person
from vexa_meeting_api.machinery.infra.logs import log_event
from vexa_meeting_api.meeting.calls import customer_server, join as people
from vexa_meeting_api.meeting.calls.deployment import Calls
from vexa_meeting_api.meeting.calls.errors import (
    CallFull, CallRequestRefused, CallsMisconfigured, CallServerFailed, NoSuchCall, OwnServerUnavailable,
)
from vexa_meeting_api.meeting.calls.limits import CallLimits
from vexa_meeting_api.meeting.calls.ports import LiveKitServers

#: One answer for a wrong link, an ended call and a room that never was.
NO_SUCH_CALL = {"error": "no_such_call", "message": "This call has ended, or the link is not valid."}
CALL_FULL = {"error": "call_full", "message": "This call is full. Try again when someone has left."}
NOT_DEPLOYED = {"error": "calls_not_deployed",
                "message": "calls are not deployed here: no LiveKit server is configured"}


def build_router(calls: Optional[Calls], servers: Optional[LiveKitServers] = None) -> APIRouter:
    router = APIRouter()
    person = [Depends(require_person)]

    def deployed() -> Calls:
        if calls is None:
            raise HTTPException(status_code=503, detail=NOT_DEPLOYED)
        return calls

    @router.get("/calls", dependencies=person)
    async def settings(x_user_id: Optional[str] = Header(default=None)):
        """Whether calls can be started here, and what a new one tells its participants."""
        resolve_user_id(x_user_id)
        if calls is None:
            return {"deployed": False}
        try:
            limits = CallLimits.from_env()
        except CallsMisconfigured as e:
            raise HTTPException(status_code=503, detail=str(e))
        return {"deployed": True, "transcribed": True, "shared_screen_transcribed": limits.screen_share_audio}

    @router.get("/calls/server", dependencies=person)
    async def own_server(x_user_id: Optional[str] = Header(default=None)):
        """The caller's own LiveKit server, without its secret; null when they saved none."""
        return await _answer(customer_server.read(servers, resolve_user_id(x_user_id)))

    @router.put("/calls/server", dependencies=person)
    async def save_own_server(request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        return await _answer(customer_server.save(servers, user_id, await _body(request)))

    @router.delete("/calls/server", status_code=204, dependencies=person)
    async def forget_own_server(x_user_id: Optional[str] = Header(default=None)):
        await _answer(customer_server.forget(servers, resolve_user_id(x_user_id)))
        return Response(status_code=204)

    @router.post("/calls/{room}/link", dependencies=person)
    async def link(room: str, request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        body = await _body(request)
        return await _answer(people.link(deployed(), room, user_id=user_id, renew=body.get("renew") is True))

    @router.post("/calls/{room}/join", dependencies=person)
    async def join(room: str, request: Request, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        return await _join(room, await _body(request), user_id)

    @router.post("/calls/{room}/guest")
    async def guest(room: str, request: Request):
        return await _join(room, await _body(request), None)

    @router.post("/calls/{room}/look")
    async def look(room: str, request: Request):
        body = await _body(request)
        return await _answer(people.look(deployed(), room, invite=body.get("invite")))

    @router.post("/calls/{room}/choice")
    async def choice(room: str, request: Request):
        body = await _body(request)
        return await _answer(people.choose(deployed(), room, seat=body.get("seat"),
                                           transcribe=body.get("transcribe")))

    @router.delete("/calls/{room}/participants/{identity}", status_code=204, dependencies=person)
    async def remove(room: str, identity: str, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        await _answer(people.remove(deployed(), room, user_id=user_id, identity=identity))
        return Response(status_code=204)

    @router.delete("/calls/{room}", status_code=204, dependencies=person)
    async def end(room: str, x_user_id: Optional[str] = Header(default=None)):
        user_id = resolve_user_id(x_user_id)
        await _answer(people.end_for_everyone(deployed(), room, user_id=user_id))
        return Response(status_code=204)

    async def _join(room: str, body: dict, user_id: Optional[int]) -> dict:
        return await _answer(people.join(deployed(), room, invite=body.get("invite"), name=body.get("name"),
                                         transcribe=body.get("transcribe"), seat=body.get("seat"), user_id=user_id))

    return router


async def _body(request: Request) -> dict:
    """The JSON object sent, or an empty one when nothing was."""
    if not await request.body():
        return {}
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="the body must be a JSON object")
    return body


async def _answer(step: Awaitable[Any]) -> Any:
    try:
        return await step
    except NoSuchCall:
        raise HTTPException(status_code=404, detail=NO_SUCH_CALL)
    except CallRequestRefused as e:
        raise HTTPException(status_code=422, detail=str(e))
    except CallFull:
        raise HTTPException(status_code=409, detail=CALL_FULL)
    except CallsMisconfigured as e:
        log_event("calls_misconfigured", audience="system", level="error", span="calls",
                  fields={"setting": e.setting, "minimum": e.minimum})
        raise HTTPException(status_code=503, detail=str(e))
    except OwnServerUnavailable as e:
        raise HTTPException(status_code=503, detail={"error": "own_server_unavailable", "message": str(e)})
    except CallServerFailed as e:
        log_event("call_server_failed", audience="system", level="error", span="calls", fields={"reason": str(e)})
        raise HTTPException(status_code=503, detail={"error": "call_server_failed",
                                                     "message": "The call server does not answer. Try again."})
