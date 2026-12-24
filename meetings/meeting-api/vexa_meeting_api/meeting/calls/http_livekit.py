"""`CallRooms` over LiveKit's room service: Twirp over HTTP, one admin token per call.

`POST {http_url}/twirp/livekit.RoomService/<Method>`, JSON body, `Authorization: Bearer <admin token>`.
"""
from __future__ import annotations

import json

from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig, admin_token


class LiveKitRefused(RuntimeError):
    """The room service answered 4xx or 5xx. The message names the method and the status."""


class RoomService:
    """The Twirp room service over httpx (an injected AsyncClient in tests)."""

    def __init__(self, cfg: LiveKitConfig, http=None) -> None:
        self._cfg = cfg
        self._http = http

    async def _call(self, method: str, room: str, body: dict) -> dict:
        import httpx

        url = f"{self._cfg.http_url}/twirp/livekit.RoomService/{method}"
        headers = {"Authorization": f"Bearer {admin_token(self._cfg, room=room)}",
                   "Content-Type": "application/json"}
        if self._http is not None:
            resp = await self._http.post(url, json=body, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(url, json=body, headers=headers)
        if resp.status_code >= 400:
            raise LiveKitRefused(f"livekit {method} answered {resp.status_code}")
        return resp.json() if resp.content else {}

    async def create_room(self, room: str, *, metadata: dict, empty_timeout_sec: int,
                          departure_timeout_sec: int, max_participants: int) -> dict:
        return await self._call("CreateRoom", room, {
            "name": room,
            "metadata": json.dumps(metadata, separators=(",", ":")),
            "empty_timeout": int(empty_timeout_sec),
            "departure_timeout": int(departure_timeout_sec),
            "max_participants": int(max_participants),
        })

    async def update_metadata(self, room: str, metadata: dict) -> dict:
        return await self._call("UpdateRoomMetadata", room, {
            "room": room, "metadata": json.dumps(metadata, separators=(",", ":"))})

    async def list_participants(self, room: str) -> list[dict]:
        return list((await self._call("ListParticipants", room, {"room": room})).get("participants") or [])

    async def delete_room(self, room: str) -> None:
        await self._call("DeleteRoom", room, {"room": room})
