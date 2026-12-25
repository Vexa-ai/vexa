"""A person's own LiveKit server: kept in the credential broker, and joined by the same listener as our own calls.

The address comes from a person and the listener connects to it from inside this deployment, so it is held to the rule
of every such address (`vexa_shared.outbound_url`): when saved, as written; at each start, with every address its name
resolves to; the listener checks again when it connects, and every address the server names to it. An operator admits a
server on the internal network the way they admit an on-prem meeting server, with `VEXA_MEETING_HOST_ALLOW`. The key never comes back to this service: the broker signs the listener's token.

The operator offers this with `CALL_OWN_SERVERS`. While it is off nothing can be saved or started, and what was saved
before can still be read and destroyed.
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import replace
from typing import Any, Optional

from vexa_meeting_api.bots.bot_accounts.errors import BrokerError, BrokerNotFound
from vexa_meeting_api.bots.spawn.meeting_host import MEETING_HOST_ALLOW_ENV, meeting_host_allowance
from vexa_meeting_api.meeting.calls.errors import CallRequestRefused, OwnServerUnavailable
from vexa_meeting_api.meeting.calls.limits import CallLimits
from vexa_meeting_api.meeting.calls.ports import LiveKitServers
from vexa_meeting_api.meeting.calls.start import LISTENER_TOKEN_MARGIN_SEC, PreparedCall, listener_block
from vexa_shared import outbound_url

#: How a meeting in a person's own room is named; a room of ours is `call-…`.
OWN_ROOM_PREFIX = "lk-"
#: The broker signs no longer token than this.
LONGEST_TOKEN_SEC = 90000
#: The room is somebody else's to fill, so the listener waits longer for the first person than in a room of ours.
FIRST_JOIN_TIMEOUT_SEC = 300

ADDRESS = re.compile(r"wss://[^\s@?#]{1,500}")
API_KEY = re.compile(r"[!-~]{1,128}")
API_SECRET = re.compile(r"[!-~]{16,512}")
ROOM = re.compile(r"[^\x00-\x1f\x7f]{1,256}")


async def save(servers: Optional[LiveKitServers], user_id: int, body: dict) -> dict:
    """Keep the person's server, in place of the one they had."""
    _offered(CallLimits.from_env())
    url = _field(body, "url", ADDRESS, "a wss:// address with no user name, query or fragment").rstrip("/")
    api_key = _field(body, "api_key", API_KEY, "the server's API key")
    api_secret = _field(body, "api_secret", API_SECRET, "the server's API secret, at least 16 characters")
    _check_address(url, resolve=False)
    server, _ = await _ask(servers, user_id, "save", url=url, api_key=api_key, api_secret=api_secret)
    return {"server": server}


async def read(servers: Optional[LiveKitServers], user_id: int) -> dict:
    server, _ = await _ask(servers, user_id, "read")
    return {"server": server}


async def forget(servers: Optional[LiveKitServers], user_id: int) -> None:
    """Destroy the saved key. Nothing to do where none can be kept, nor where the store does not know the request: a
    store from before own servers never kept such a key."""
    if servers is None:
        return
    try:
        await servers.livekit_server(user_id, "delete")
    except BrokerNotFound:
        return
    except BrokerError as e:
        raise OwnServerUnavailable(str(e)) from None


async def prepare_own_room(servers: Optional[LiveKitServers], *, user_id: int, room: Any,
                           transcribe: Any = None) -> PreparedCall:
    """The listener's block for a room on the person's server. Nothing is made there: who may join, and what they
    are told before they do, is the server's owner's."""
    room = _field({"livekit_room": room}, "livekit_room", ROOM, "a room's name, at most 256 characters")
    if transcribe not in (None, True):
        raise CallRequestRefused("a room of your own LiveKit server is joined only to transcribe it")
    limits = _offered(CallLimits.from_env())
    limits = replace(limits, first_join_timeout_sec=FIRST_JOIN_TIMEOUT_SEC)
    server, _ = await _ask(servers, user_id, "read")
    if server is None:
        raise CallRequestRefused("save your LiveKit server first: PUT /calls/server")
    await asyncio.to_thread(_check_address, server["url"], resolve=True)
    kept, token = await _ask(servers, user_id, "listen", room=room,
                             ttl_sec=min(limits.max_duration_sec + LISTENER_TOKEN_MARGIN_SEC, LONGEST_TOKEN_SEC))
    if not token or not kept or kept["url"] != server["url"]:
        raise OwnServerUnavailable("the LiveKit server was changed meanwhile")
    return PreparedCall(
        native_meeting_id=meeting_id_of(server["url"], room),
        transcribed=True,
        invocation=listener_block(server["url"], room, token, limits, own_server=True),
        data={"room": room, "url": server["url"], "session_id": None, "transcribed": True,
              "transcription_switchable": False, "max_duration_sec": limits.max_duration_sec},
        notice=None,
    )


def _offered(limits: CallLimits) -> CallLimits:
    if not limits.own_servers:
        raise OwnServerUnavailable("this deployment does not transcribe rooms of your own LiveKit server "
                                   "(CALL_OWN_SERVERS is off)")
    return limits


def meeting_id_of(url: str, room: str) -> str:
    """The same for the same room, so a second start while one listens is refused as any duplicate is."""
    return OWN_ROOM_PREFIX + hashlib.sha256(f"{url}\n{room}".encode()).hexdigest()[:16]


def _field(body: dict, name: str, shape: re.Pattern, wanted: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not shape.fullmatch(value.strip()):
        raise CallRequestRefused(f"'{name}' must be {wanted}")
    return value.strip()


def _check_address(url: str, *, resolve: bool) -> None:
    try:
        outbound_url.validate_url("https" + url[len("wss"):], what="'url'", resolve=resolve,
                                  allow=meeting_host_allowance() or None)
    except outbound_url.SSRFError as e:
        raise CallRequestRefused(f"{e}. A server on the internal network is admitted only when the operator lists "
                                 f"it in {MEETING_HOST_ALLOW_ENV}") from None


async def _ask(servers: Optional[LiveKitServers], user_id: int, action: str, **fields: Any):
    if servers is None:
        raise OwnServerUnavailable("this deployment has no credential broker to keep a LiveKit key in")
    try:
        return await servers.livekit_server(user_id, action, **fields)
    except BrokerError as e:
        raise OwnServerUnavailable(str(e)) from None
