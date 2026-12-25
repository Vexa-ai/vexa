"""`CallRooms` over LiveKit's room service: Twirp over HTTP, one admin token per call.

`POST {http_url}/twirp/livekit.RoomService/<Method>`, JSON body, `Authorization: Bearer <admin token>`.
"""
from __future__ import annotations

import json
import time
from typing import Optional

from vexa_meeting_api.meeting.calls.errors import CallServerFailed, NoSuchCall
from vexa_meeting_api.meeting.calls.livekit_tokens import LiveKitConfig, admin_token


class LiveKitRefused(CallServerFailed):
    """The room service answered 4xx or 5xx, or not at all. The message names the method and the status."""

    def __init__(self, method: str, status: Optional[int]):
        super().__init__(f"livekit {method} answered {status}" if status else f"livekit {method} did not answer")
        self.status = status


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
        try:
            if self._http is not None:
                resp = await self._http.post(url, json=body, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(url, json=body, headers=headers)
        except httpx.HTTPError as e:
            raise LiveKitRefused(method, None) from e
        if resp.status_code >= 400:
            raise LiveKitRefused(method, resp.status_code)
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

    async def read_metadata(self, room: str) -> Optional[dict]:
        rooms = (await self._call("ListRooms", room, {"names": [room]})).get("rooms") or []
        for found in rooms:
            if found.get("name") == room:
                try:
                    notice = json.loads(found.get("metadata") or "null")
                except ValueError:
                    return None
                return notice if isinstance(notice, dict) else None
        return None

    async def set_attributes(self, room: str, identity: str, attributes: dict) -> None:
        await self._on_participant("UpdateParticipant", room, identity, {"attributes": attributes})

    async def remove_participant(self, room: str, identity: str) -> None:
        # The server refuses every token of theirs signed before this second, if it runs with `token_revocation`.
        await self._on_participant("RemoveParticipant", room, identity, {"revoke_token_ts": int(time.time())})

    async def _on_participant(self, method: str, room: str, identity: str, more: dict) -> None:
        """A step on somebody in the room; `NoSuchCall` when they are not there."""
        try:
            await self._call(method, room, {"room": room, "identity": identity, **more})
        except LiveKitRefused as e:
            if e.status == 404:
                raise NoSuchCall() from e
            raise

    async def list_participants(self, room: str) -> list[dict]:
        """The people in the room; `NoSuchCall` when the room is not there."""
        try:
            answer = await self._call("ListParticipants", room, {"room": room})
        except LiveKitRefused as e:
            if e.status == 404:
                raise NoSuchCall() from e
            raise
        return list(answer.get("participants") or [])

    async def delete_room(self, room: str) -> None:
        await self._call("DeleteRoom", room, {"room": room})
