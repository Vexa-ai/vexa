"""The websockets, and the two voice-note rows that sit beside them.

A websocket is not a manifest row. Each authenticates once, at the upgrade, is held to the scopes of the row
it stands for, and hands over to its own module in ``forward``.
"""
from __future__ import annotations

import os
import re
from typing import FrozenSet, Mapping, Optional

from fastapi import FastAPI, Request, WebSocket

from vexa_gateway.admission import Admission
from vexa_gateway.forward import run_jitsi_relay, run_multiplex, run_vnc_relay, run_voice_note_relay
from vexa_gateway.logs import TRACE_HEADER, get_trace_id
from vexa_gateway.ports import Authorizer, RedisBus
from vexa_gateway.route_table import Assembly
from vexa_gateway.routing.routes.meetings import MeetingApi

_PAGE_ORIGIN = re.compile(r"https://[a-z0-9.-]+(:[0-9]{1,5})?|http://localhost(:[0-9]{1,5})?")


def register(app: FastAPI, authorizer: Authorizer, redis: RedisBus, table: Assembly, admission: Admission,
             meeting_api: MeetingApi, *, identity_key=None, rate_limiter=None, voice_note_dialer=None,
             vnc_connect=None, vnc_ticket_origins: Optional[str] = None) -> None:
    """Register the websockets and the voice-note rows."""
    origins = ticket_origins(vnc_ticket_origins)

    # Live transcripts, bot status and chat of the meetings a client subscribes to.
    @app.websocket("/ws")
    async def websocket_multiplex(ws: WebSocket):
        await run_multiplex(ws, authorizer, redis, route_scopes=table.scopes)

    # Ask the person's client to open the recorder; meeting-api refuses it when nobody is present.
    @app.post("/voice-notes/recorder")
    async def voice_note_recorder(request: Request):
        return await meeting_api.forward(request)

    # The audio socket's path asked for without an upgrade: meeting-api answers 426.
    @app.get("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream_without_upgrade(native_meeting_id: str, request: Request):
        return await meeting_api.forward(request)

    def voice_note_headers(user: Mapping) -> dict:
        return {**admission.identity_headers(user), TRACE_HEADER: get_trace_id() or ""}

    # A voice note's audio, relayed to meeting-api with the signed identity.
    @app.websocket("/voice-notes/{native_meeting_id}/stream")
    async def voice_note_stream(ws: WebSocket, native_meeting_id: str):
        await run_voice_note_relay(
            ws, native_meeting_id, authorizer=authorizer, route_scopes=table.scopes,
            sign_headers=voice_note_headers, dialer=voice_note_dialer or _production_dialer(),
            upstream_base=meeting_api.base_url, rate_limiter=rate_limiter)

    # A self-hosted Jitsi server sends a room's sound, and the names in it. It holds no Vexa key: meeting-api knows
    # the server by its own secret.
    @app.websocket("/jitsi-bridge/{server_id}/stream")
    async def jitsi_bridge_stream(ws: WebSocket, server_id: str):
        await run_jitsi_relay(ws, server_id, "stream", dialer=voice_note_dialer or _production_dialer(),
                              upstream_base=meeting_api.base_url)

    @app.websocket("/jitsi-bridge/{server_id}/names")
    async def jitsi_bridge_names(ws: WebSocket, server_id: str):
        await run_jitsi_relay(ws, server_id, "names", dialer=voice_note_dialer or _production_dialer(),
                              upstream_base=meeting_api.base_url)

    # The live view of a bot-account sign-in session, relayed to meeting-api. Held to the session's GET row.
    @app.websocket("/bot-accounts/sessions/{session_id}/vnc")
    async def bot_account_session_vnc(ws: WebSocket, session_id: str):
        await run_vnc_relay(ws, session_id, authorizer=authorizer, route_scopes=table.scopes,
                            meeting_api_url=meeting_api.base_url, identity_key=identity_key,
                            connect=vnc_connect, ticket_origins=origins)


def ticket_origins(configured: Optional[str]) -> FrozenSet[str]:
    """The page origins a live-view ticket is admitted from.

    Comma-separated and exact; ``None`` reads ``VEXA_VNC_TICKET_ORIGINS``. Only https origins and
    http://localhost are kept; with none, no ticket is admitted.
    """
    listed = os.environ.get("VEXA_VNC_TICKET_ORIGINS", "") if configured is None else configured
    origins = (origin.strip().rstrip("/") for origin in listed.split(","))
    return frozenset(origin for origin in origins if _PAGE_ORIGIN.fullmatch(origin))


def _production_dialer():
    from vexa_gateway.adapters import WebsocketsDialer  # noqa: PLC0415 — the real clients load only in the service

    return WebsocketsDialer()
