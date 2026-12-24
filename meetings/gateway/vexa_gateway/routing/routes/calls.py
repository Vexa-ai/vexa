"""``/calls/*``: the people of a call, forwarded to the Meeting API.

A signed-in person's rows take their key like any other. A guest has no key: their three rows carry the call link's
secret, or the seat they were given, in the body, and the Meeting API verifies it. Those go through the same
keyless door as ``/connect``: a capped body, capped calls from each address (a choice: for each seat), no identity added.
"""
from __future__ import annotations

import hashlib
import json
from typing import Optional

from fastapi import FastAPI, Path, Request

from vexa_gateway.ports import DownstreamClient
from vexa_gateway.routing.routes.connect import AddressCap, KeylessDoor
from vexa_gateway.routing.routes.meetings import MeetingApi

ROOM = r"^call-[0-9a-f]{12}$"
#: The dashboard passes its visitors on from its own address, so one address may be a whole deployment's guests.
GUEST_BURST = 120
GUEST_REFILL_PER_SEC = 4


def register(app: FastAPI, downstream: DownstreamClient, meeting_api: MeetingApi,
             limiter: Optional[AddressCap] = None) -> None:
    """Register the rows. ``limiter`` caps the guests' calls: anything with ``allow(address)``."""
    if limiter is None:
        limiter = AddressCap(capacity=GUEST_BURST, refill_per_sec=GUEST_REFILL_PER_SEC)
    door = KeylessDoor(downstream, limiter)
    #: Refusing to be transcribed is counted for each seat apart, so nobody else can use up a person's way to it.
    #: A made-up seat costs the Meeting API one signature check and no request to the media server.
    choices = KeylessDoor(downstream, AddressCap(capacity=GUEST_BURST, refill_per_sec=GUEST_REFILL_PER_SEC))

    @app.get("/calls")
    async def call_settings(request: Request):
        return await meeting_api.forward(request)

    @app.api_route("/calls/server", methods=["GET", "PUT", "DELETE"])
    async def own_livekit_server(request: Request):
        return await meeting_api.forward(request)

    @app.post("/calls/{room}/link")
    async def call_link(request: Request, room: str = Path(pattern=ROOM)):
        return await meeting_api.forward(request)

    @app.post("/calls/{room}/join")
    async def join_call(request: Request, room: str = Path(pattern=ROOM)):
        return await meeting_api.forward(request)

    @app.delete("/calls/{room}/participants/{identity}")
    async def remove_from_call(identity: str, request: Request, room: str = Path(pattern=ROOM)):
        return await meeting_api.forward(request)

    @app.delete("/calls/{room}")
    async def end_call(request: Request, room: str = Path(pattern=ROOM)):
        return await meeting_api.forward(request)

    @app.post("/calls/{room}/look")
    async def look_at_call(request: Request, room: str = Path(pattern=ROOM)):
        return await door.forward(request, f"{meeting_api.base_url}/calls/{room}/look")

    @app.post("/calls/{room}/guest")
    async def join_call_as_guest(request: Request, room: str = Path(pattern=ROOM)):
        return await door.forward(request, f"{meeting_api.base_url}/calls/{room}/guest")

    @app.post("/calls/{room}/choice")
    async def choose_in_call(request: Request, room: str = Path(pattern=ROOM)):
        return await choices.forward(request, f"{meeting_api.base_url}/calls/{room}/choice",
                                     counted_for=lambda body: _seat_of(room, body))


def _seat_of(room: str, body: bytes) -> str:
    """The seat a body claims in this room, as a digest; every body without one counts as the same."""
    try:
        seat = json.loads(body).get("seat")
    except (ValueError, AttributeError, RecursionError):
        seat = None
    claimed = seat if isinstance(seat, str) else ""
    return hashlib.sha256(f"{room}\n{claimed}".encode("utf-8", "surrogatepass")).hexdigest()
