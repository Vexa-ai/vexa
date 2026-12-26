"""A launch with this source, from the request to the bridge's sound, through the service itself."""
from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vexa_meeting_api import create_app
from vexa_meeting_api.bots.spawn.fakes import FakeRuntimeClient, InMemoryMeetingRepo
from vexa_meeting_api.outputs.voice_notes import InMemoryAudioStreamWriter
from vexa_meeting_api.platforms.jitsi_bridge import InMemoryExpectedRooms, servers_from_env
from vexa_meeting_api.bots.spawn.errors import MaxBotsExceeded, MeetingStopped, StartsBusy
from vexa_meeting_api.bots.workloads.errors import SpawnFailed
from vexa_meeting_api.platforms.jitsi_bridge import start as start_module
from vexa_meeting_api.platforms.jitsi_bridge.servers import DeclaredServers, read_servers
from vexa_meeting_api.platforms.jitsi_bridge.start import room_starter
from vexa_meeting_api.platforms.jitsi_bridge.tests.bridge_stand_in import (
    CONFERENCE, OWNER, SECRET, SESSION_END, media, server, start,
)

pytest.importorskip("vexa_meeting_api.bots.spawn.steps.source_grant",
                    reason="the service cannot prepare an official source for a meeting yet")
from vexa_meeting_api.bots.spawn.source import SourceAsk, SourceGrantFailed  # noqa: E402
from vexa_meeting_api.platforms.jitsi_bridge.grants import JitsiBridgeGrants  # noqa: E402

ADMIN = "test-admin-token"
LINK = "https://meet.example.org/Weekly"


def ask(**more) -> SourceAsk:
    return SourceAsk(**{"kind": "jitsi_bridge", "meeting_id": 1, "user_id": OWNER, "session_uid": "run-a",
                        "platform": "jitsi", "native_meeting_id": "Weekly@meet.example.org", "meeting_url": LINK, **more})


class Service:
    def __init__(self, monkeypatch, context=None, **declared):
        monkeypatch.setenv("MEETING_TOKEN_SECRET", ADMIN)
        monkeypatch.setenv("TRANSCRIPTION_SERVICE_URL", "http://stt:8000/v1/audio/transcriptions")
        monkeypatch.setenv("TRANSCRIPTION_SERVICE_TOKEN", "stt-token")
        monkeypatch.setenv("VEXA_JITSI_HOSTS", "meet.example.org")
        monkeypatch.setenv("VEXA_JITSI_SERVERS", json.dumps([server(**declared)]))
        self.runtime, self.repo = FakeRuntimeClient(), InMemoryMeetingRepo()
        self.writer, self.rooms = InMemoryAudioStreamWriter(), InMemoryExpectedRooms()
        self.grants = JitsiBridgeGrants(servers_from_env(), self.rooms, self.writer)
        of_kind = {"jitsi_bridge": self.grants}

        self.context = context

        async def bot_context(_user):
            return self.context

        self.client = TestClient(create_app(
            meeting_repo=self.repo, runtime=self.runtime, token_secret=ADMIN, voice_note_writer=self.writer,
            source_grants=of_kind, jitsi_rooms=self.rooms,
            jitsi_start_room=room_starter(self.repo, self.runtime, authority=None, bot_context=bot_context,
                                          token_secret=ADMIN, redis_url="redis://test", source_grants=of_kind)))

    def ask_for(self, user=OWNER, link=LINK):
        return self.client.post("/bots", headers={"x-user-id": str(user)},
                                json={"platform": "jitsi", "meeting_url": link, "source": "jitsi_bridge"})

    def bridge(self):
        return self.client.websocket_connect(f"/jitsi-bridge/office/stream?room=weekly&meeting={CONFERENCE}",
                                             headers={"authorization": f"Bearer {SECRET}"})

    def launched(self):
        return json.loads(self.runtime.specs[-1]["env"]["VEXA_BOT_CONFIG"])


def send_and_end(ws) -> int:
    for message in (start(), media(), SESSION_END):
        ws.send_text(message)
    with pytest.raises(WebSocketDisconnect) as gone:
        ws.receive_text()
    return gone.value.code


def test_the_bridge_reaches_the_meeting_that_was_asked_for(monkeypatch):
    service = Service(monkeypatch)
    asked = service.ask_for()
    assert asked.status_code == 201, asked.text
    stream = f"voice_note:meeting:{asked.json()['id']}:audio"
    assert service.launched()["source"] == {"kind": "jitsi_bridge", "grant": {"stream": stream}}
    with service.bridge() as ws:
        assert send_and_end(ws) == 1000
    assert len(service.writer.entries[stream]) == 4
    assert SECRET not in json.dumps(service.runtime.specs[-1])


@pytest.mark.parametrize("user, link, code", [
    (8, LINK, "jitsi_server_not_declared"), (OWNER, "https://meet.jit.si/Weekly", "jitsi_server_not_declared")])
def test_a_server_somebody_else_declared_gives_nothing(monkeypatch, user, link, code):
    service = Service(monkeypatch)
    refused = service.ask_for(user, link)
    assert refused.status_code == 502, refused.text
    assert refused.json()["detail"]["code"] == code
    assert service.rooms.runs == {} and service.runtime.specs == []


def test_a_room_that_begins_starts_its_owners_meeting(monkeypatch):
    service = Service(monkeypatch, context={"max_concurrent": 3}, starts_by_itself=True)
    with service.bridge() as ws:
        assert send_and_end(ws) == 1000
    launched = service.launched()
    assert launched["source"]["kind"] == "jitsi_bridge"
    assert launched["meetingUrl"] == "https://meet.example.org/weekly"


@pytest.mark.parametrize("context", [
    None, {"max_concurrent": 0}, {"max_concurrent": 3, "auto_join_block": ["example.org"]},
    {"max_concurrent": 3, "auto_join_block": ["not readable"]}])
def test_nothing_starts_by_itself_past_the_owners_limits_or_block_list(monkeypatch, context):
    service = Service(monkeypatch, context=context, starts_by_itself=True)
    with service.bridge() as ws, pytest.raises(WebSocketDisconnect) as gone:
        ws.receive_text()
    assert gone.value.code == 4404 and service.runtime.specs == []


def test_a_room_whose_start_failed_starts_on_the_next_connection(monkeypatch):
    service = Service(monkeypatch, context=None, starts_by_itself=True)
    with service.bridge() as ws, pytest.raises(WebSocketDisconnect) as gone:
        ws.receive_text()
    assert gone.value.code == 4404 and service.runtime.specs == []
    service.context = {"max_concurrent": 3}
    with service.bridge() as ws:
        assert send_and_end(ws) == 1000
    assert service.launched()["meetingUrl"] == "https://meet.example.org/weekly"


def test_a_room_the_owner_blocked_is_not_tried_again(monkeypatch):
    service = Service(monkeypatch, context={"max_concurrent": 3, "auto_join_block": ["example.org"]},
                      starts_by_itself=True)
    for _ in range(2):
        with service.bridge() as ws, pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_text()
        assert gone.value.code == 4404
    service.context = {"max_concurrent": 3}
    with service.bridge() as ws, pytest.raises(WebSocketDisconnect) as gone:
        ws.receive_text()
    assert gone.value.code == 4404 and service.runtime.specs == []


def test_a_launch_that_failed_after_its_meeting_was_written_is_not_tried_again(monkeypatch):
    service = Service(monkeypatch, context={"max_concurrent": 3}, starts_by_itself=True)
    service.runtime._fail = True
    for _ in range(2):
        with service.bridge() as ws, pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_text()
        assert gone.value.code == 4404
    assert len(service.runtime.specs) == 1 and len(service.repo._meetings) == 1


@pytest.mark.parametrize("raised, again", [
    (MaxBotsExceeded(OWNER, 1), True), (StartsBusy("busy"), True),
    (MeetingStopped("stopped while it started"), False), (SpawnFailed(), False), (RuntimeError("bug"), False)])
async def test_only_a_start_that_wrote_no_meeting_is_tried_again(monkeypatch, raised, again):
    async def request_bot(*_a, **_k):
        raise raised

    monkeypatch.setattr(start_module, "request_bot", request_bot)

    async def bot_context(_user):
        return {"max_concurrent": 3}

    start_room = start_module.room_starter(None, None, authority=None, bot_context=bot_context)
    jitsi = DeclaredServers(read_servers(json.dumps([server(starts_by_itself=True)]))).proven("office", SECRET)
    assert await start_room(jitsi, "weekly") is (not again)


async def test_a_grant_empties_the_stream_and_is_taken_back(monkeypatch):
    service = Service(monkeypatch)
    stream = "voice_note:meeting:1:audio"
    await service.writer.end(stream, ttl_sec=1)
    first = await service.grants.make(ask())
    assert stream not in service.writer.entries
    assert first.grant == {"stream": stream}
    await service.grants.make(ask(meeting_id=2, session_uid="run-b"))
    await service.grants.forget(json.loads(json.dumps(first.keep)))
    assert await service.rooms.run_for("office", "weekly") == "2:run-b"


async def test_a_late_end_of_an_earlier_run_leaves_the_continued_meetings_stream(monkeypatch):
    service = Service(monkeypatch)
    first = await service.grants.make(ask(session_uid="run-a"))
    await service.grants.make(ask(session_uid="run-b"))
    await service.writer.end(first.grant["stream"], ttl_sec=60)
    await service.grants.forget(first.keep)
    assert first.grant["stream"] in service.writer.entries
    assert await service.rooms.run_for("office", "weekly") == "1:run-b"


async def test_a_meeting_continued_while_its_last_run_still_ends_keeps_its_room(monkeypatch):
    """The end of a run takes a moment after the row says so, and the owner may ask again in that moment."""
    service, asked = Service(monkeypatch), {"platform": "jitsi", "meeting_url": LINK, "source": "jitsi_bridge"}
    http = {}

    async def finalizer(meeting_id):
        if "again" not in http:
            http["again"] = await http["client"].post("/bots", headers={"x-user-id": str(OWNER)},
                                                      json={**asked, "continue_meeting": True})
            await service.writer.append(f"voice_note:meeting:{meeting_id}:audio", b"new run", ttl_sec=60)
        return 0

    app = create_app(meeting_repo=service.repo, runtime=service.runtime, token_secret=ADMIN,
                     voice_note_writer=service.writer, source_grants={"jitsi_bridge": service.grants},
                     jitsi_rooms=service.rooms, transcript_finalizer=finalizer)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        http["client"] = client
        first = await client.post("/bots", headers={"x-user-id": str(OWNER)}, json=asked)
        assert first.status_code == 201, first.text
        run = service.launched()["connectionId"]
        for event in ({"status": "joining"}, {"status": "awaiting_admission"}, {"status": "active"},
                      {"status": "completed", "completion_reason": "left_alone"}):
            code, answer = await app.state.apply_lifecycle_event({"connection_id": run, **event})
            assert code == 200, answer
    assert http["again"].status_code == 201, http["again"].text
    newer = service.launched()["connectionId"]
    meeting = first.json()["id"]
    assert newer != run and http["again"].json()["id"] == meeting
    assert service.rooms.runs == {("office", "weekly"): f"{meeting}:{newer}"}
    assert service.writer.entries[f"voice_note:meeting:{meeting}:audio"]
    assert service.repo._meetings[meeting]["data"]["source_keep"]["run"] == newer


async def test_a_link_with_no_room_is_a_plain_failure(monkeypatch):
    with pytest.raises(SourceGrantFailed) as failed:
        await Service(monkeypatch).grants.make(ask(meeting_url="https://meet.example.org/"))
    assert failed.value.code == "jitsi_link_not_readable"
