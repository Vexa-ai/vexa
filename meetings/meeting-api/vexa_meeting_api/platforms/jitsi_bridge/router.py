"""The two sockets a declared Jitsi server opens. The gateway relays both; the server proves itself here."""
from __future__ import annotations

from fastapi import APIRouter, WebSocket

from vexa_meeting_api.platforms.jitsi_bridge.door import Door, serve_names, serve_sound


def build_router(door: Door) -> APIRouter:
    router = APIRouter()

    @router.websocket("/jitsi-bridge/{server_id}/stream")
    async def jitsi_bridge_stream(ws: WebSocket, server_id: str):
        await serve_sound(door, ws, server_id)

    @router.websocket("/jitsi-bridge/{server_id}/names")
    async def jitsi_bridge_names(ws: WebSocket, server_id: str):
        await serve_names(door, ws, server_id)

    return router
