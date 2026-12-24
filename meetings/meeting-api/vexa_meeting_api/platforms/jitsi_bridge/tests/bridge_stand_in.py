"""What a Jitsi server sends, as Jitsi publishes it (links in the README), with invented people; and a service with the
two doors alone."""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vexa_meeting_api.outputs.voice_notes import InMemoryAudioStreamWriter
from vexa_meeting_api.platforms.jitsi_bridge import DeclaredServers, InMemoryExpectedRooms, build_router
from vexa_meeting_api.platforms.jitsi_bridge.door import Door
from vexa_meeting_api.platforms.jitsi_bridge.servers import read_servers

SECRET = "a-secret-made-for-this-test"
OWNER = 7
CONFERENCE = "0f6a3c1e-6d0b-4c55-9c2a-3f8f5f1f7a10"


def server(**more) -> dict:
    return {"id": "office", "owner_id": OWNER, "host": "meet.example.org",
            "secret_sha256": hashlib.sha256(SECRET.encode()).hexdigest(), **more}


def start(tag: str = "abcd1234-a0", endpoint: str | None = "abcd1234", encoding: str = "opus") -> str:
    custom = {"customParameters": {"endpointId": endpoint}} if endpoint else {}
    return json.dumps({"event": "start", "sequenceNumber": "1", "start": {
        "tag": tag, "mediaFormat": {"encoding": encoding, "sampleRate": 48000, "channels": 2}, **custom}})


def media(tag: str = "abcd1234-a0", chunk: str = "31456", timestamp: str = "268460", payload: str = "+P/+") -> str:
    return json.dumps({"event": "media", "sequenceNumber": "2", "media": {
        "tag": tag, "chunk": chunk, "timestamp": timestamp, "payload": payload}})


def participant(endpoint: str, name: str) -> str:
    return json.dumps({"event": "participant", "participant": {"endpointId": endpoint, "name": name}})


PING = json.dumps({"event": "ping", "id": 123})
SESSION_END = json.dumps({"event": "session-end"})


class Service:
    def __init__(self, *, start_room=None, alive_sec: float = 60, **declared) -> None:
        self.rooms, self.writer = InMemoryExpectedRooms(), InMemoryAudioStreamWriter()
        self.servers = DeclaredServers(read_servers(json.dumps([server(**declared)])))
        app = FastAPI()
        app.include_router(build_router(Door(self.servers, self.rooms, self.writer, start_room, alive_sec)))
        self.client = TestClient(app)

    def expect(self, room: str = "weekly", run: str = "1:run-a") -> None:
        asyncio.run(self.rooms.expect("office", room, run))

    @contextlib.contextmanager
    def call(self, door: str = "stream", room: str = "weekly", *, server_id: str = "office", secret: str = SECRET,
             more: str = ""):
        with self.client.websocket_connect(f"/jitsi-bridge/{server_id}/{door}?room={room}{more}",
                                           headers={"authorization": f"Bearer {secret}"}) as ws:
            yield ws

    def written(self, meeting: int = 1) -> list[dict]:
        return [json.loads(e["f"]) if "f" in e else e for e in
                self.writer.entries.get(f"voice_note:meeting:{meeting}:audio", [])]
