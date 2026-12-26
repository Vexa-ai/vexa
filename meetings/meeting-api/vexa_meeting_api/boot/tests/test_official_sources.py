"""Which official ways a deployment offers follows from its settings alone, and what each hands a bot is safe to log."""
from __future__ import annotations

import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vexa_meeting_api import create_app
from vexa_meeting_api.boot.official_sources import official_sources
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.bots.spawn.source import OFFICIAL_SOURCES, SourceAsk
from vexa_meeting_api.doors.outbound.credential_names import is_credential_name
from vexa_meeting_api.outputs.voice_notes import InMemoryAudioStreamWriter
from vexa_meeting_api.platforms.jitsi_bridge import DeclaredServers, InMemoryExpectedRooms, JitsiServer
from vexa_meeting_api.platforms.jitsi_bridge.grants import JitsiBridgeGrants

JITSI = "VEXA_JITSI_SERVERS"
DIGEST = hashlib.sha256(b"invented").hexdigest()
JITSI_VALUE = json.dumps([{"id": "own", "owner_id": 7, "host": "meet.example.test", "secret_sha256": DIGEST}])


def made():
    return official_sources(redis=object(), repo=object(), runtime=object(), audio_writer=object(), bot_context=None,
                            spawn={"authority": None})


def test_without_settings_nothing_is_offered(monkeypatch):
    monkeypatch.delenv(JITSI, raising=False)
    found = made()
    assert (found.grants, found.jitsi_start_room) == ({}, None)


def test_without_settings_the_service_refuses_the_source_and_every_server(monkeypatch):
    """Off when unset: a request that names it starts nothing, and no secret opens either socket."""
    monkeypatch.delenv(JITSI, raising=False)
    runtime = FakeRuntimeClient()
    client = TestClient(create_app(meeting_repo=InMemoryMeetingRepo(), runtime=runtime, token_secret="invented",
                                   source_grants=made().grants, jitsi_start_room=made().jitsi_start_room))
    asked = client.post("/bots", headers={"x-user-id": "7"}, json={
        "platform": "jitsi", "meeting_url": "https://meet.jit.si/room", "source": "jitsi_bridge"})
    assert asked.status_code == 422 and runtime.specs == []
    for door in ("stream", "names"):
        with client.websocket_connect(f"/jitsi-bridge/own/{door}?room=room",
                                      headers={"authorization": "Bearer invented"}) as ws:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_text()
        assert closed.value.code == 4401


def test_every_source_a_request_may_name_can_be_switched_on(monkeypatch):
    monkeypatch.setenv(JITSI, JITSI_VALUE)
    found = made()
    assert set(found.grants) == set(OFFICIAL_SOURCES) and found.jitsi_start_room is not None


#: Fields of a grant that open nothing by themselves. Any other must have a name the logs hide as a credential's.
PLAIN = {"jitsi_bridge": {"stream"}}


async def test_every_secret_of_a_grant_has_a_name_that_the_logs_hide():
    makers = {"jitsi_bridge": JitsiBridgeGrants(DeclaredServers([JitsiServer("own", 7, "meet.example.test", DIGEST)]),
                                                InMemoryExpectedRooms(), InMemoryAudioStreamWriter())}
    links = {"jitsi_bridge": "https://meet.example.test/room"}
    assert set(makers) == set(OFFICIAL_SOURCES)
    for kind, maker in makers.items():
        ask = SourceAsk(kind=kind, meeting_id=1, user_id=7, session_uid="s", platform=OFFICIAL_SOURCES[kind],
                        native_meeting_id="room@meet.example.test", meeting_url=links[kind], bot_name="Notes")
        grant = (await maker.make(ask)).grant
        assert not [n for n, v in grant.items() if n not in PLAIN[kind] and not (isinstance(v, str) and is_credential_name(n))]
