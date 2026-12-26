"""Who may send, which meeting it reaches, and what is written of it."""
from __future__ import annotations

import asyncio
import json

import pytest
from starlette.websockets import WebSocketDisconnect

from vexa_meeting_api.platforms.jitsi_bridge.tests.bridge_stand_in import (
    CONFERENCE, PING, SESSION_END, Service, media, participant, start,
)


@pytest.fixture()
def service():
    s = Service()
    s.expect()
    return s


def closed(ws) -> int:
    with pytest.raises(WebSocketDisconnect) as gone:
        while True:
            ws.receive_text()
    return gone.value.code


def test_sound_reaches_the_stream_of_the_meeting_that_waits(service):
    with service.call() as ws:
        for message in (start(), media(), PING):
            ws.send_text(message)
        assert ws.receive_json() == {"event": "pong", "id": 123}
        ws.send_text(SESSION_END)
        assert closed(ws) == 1000
    opened, began, packet, end = service.written()
    c = opened["c"]
    assert opened == {"c": c, "open": True}
    assert began == {"c": c, "start": "abcd1234-a0", "opus": True, "who": "abcd1234"}
    assert packet == {"c": c, "tag": "abcd1234-a0", "n": 31456, "ts": 268460, "opus": "+P/+"}
    assert end == {"c": c, "over": True}


def test_a_broken_connection_is_no_end_and_the_next_one_is_told_apart(service):
    for _ in range(2):
        with service.call() as ws:
            ws.send_text(PING)
            ws.receive_json()
    first, second = service.written()
    assert first["open"] and second["open"] and first["c"] != second["c"]


@pytest.mark.parametrize("who", [
    {"secret": "wrong"}, {"secret": ""}, {"server_id": "somebody-else"}, {"server_id": "somebody-else", "secret": "x"}])
def test_only_a_declared_server_with_its_secret_may_send(service, who):
    for door in ("stream", "names"):
        with service.call(door, **who) as ws:
            assert closed(ws) == 4401
    assert service.written() == []


@pytest.mark.parametrize("room", ["another", "", "a%2Fb", "x" * 600, "%2577eekly", "Weekly"])
def test_a_room_nobody_asked_for_is_refused(service, room):
    for door in ("stream", "names"):
        with service.call(door, room) as ws:
            assert closed(ws) == 4404
    assert service.written() == []


@pytest.mark.parametrize("door", ["stream", "names"])
def test_the_servers_own_access_line_has_no_room_in_it(service, door):
    """The server writes that line when the socket is accepted, from the address as it stands then."""
    app, lines = service.client.app, []

    async def server(scope, receive, send):
        async def heard(message):
            if message["type"] == "websocket.accept":
                lines.append((scope["path"], scope["query_string"]))
            await send(message)
        await app(scope, receive, heard)

    service.client = type(service.client)(server)
    with service.call(door) as ws:
        ws.send_text("not json")
        assert closed(ws) == 4400
    assert lines == [(f"/jitsi-bridge/office/{door}", b"")]


def test_a_room_is_found_by_the_name_the_server_has_for_it(service):
    service.expect("k%c3%b6ln")
    with service.call(room="k%25c3%25b6ln") as ws:
        ws.send_text(PING)
        assert ws.receive_json()["id"] == 123


@pytest.mark.parametrize("message", [
    "not json", "[]", '{"no":"event"}', json.dumps({"event": "media"}), media(chunk="1.5"), media(timestamp="soon"),
    media(payload="***"), media(payload=""), media(payload="A" * 9000), media(tag="a b"), start(endpoint="<x>"),
    json.dumps({"event": "ping"}), "[" * 50_000])
def test_a_message_that_cannot_be_read_closes_the_socket(service, message):
    with service.call() as ws:
        ws.send_text(message)
        assert closed(ws) == 4400
    assert len(service.written()) == 1


def test_a_message_over_the_bound_closes_the_socket(service):
    with service.call() as ws:
        ws.send_text(json.dumps({"event": "info", "x": "a" * 70_000}))
        assert closed(ws) == 4413


def test_what_we_do_not_know_or_need_is_ignored(service):
    with service.call() as ws:
        ws.send_text(media(chunk="-1"))
        ws.send_text(media(timestamp="-960"))
        for event in ("info", "sources", "speakers", "something-new"):
            ws.send_text(json.dumps({"event": event}))
        ws.send_text(PING)
        assert ws.receive_json()["event"] == "pong"
    assert len(service.written()) == 1


def test_sound_that_is_not_opus_is_told_to_the_bot(service):
    with service.call() as ws:
        ws.send_text(start(encoding="pcm", endpoint=None))
        ws.send_text(PING)
        ws.receive_json()
    assert service.written()[1] == {"c": service.written()[0]["c"], "start": "abcd1234-a0", "opus": False}


def test_the_limit_on_messages_is_off_until_it_is_set(service, monkeypatch):
    def send_many() -> int:
        with service.call() as ws:
            for _ in range(200):
                ws.send_text(media())
            ws.send_text(SESSION_END)
            return closed(ws)

    assert send_many() == 1000
    monkeypatch.setenv("VEXA_JITSI_BRIDGE_MAX_MESSAGES_PER_SEC", "10")
    assert send_many() == 4429


@pytest.mark.parametrize("after", [None, "2:run-b"])
def test_the_socket_closes_when_its_meeting_is_over(after):
    service = Service(alive_sec=0.02)
    service.expect()
    with service.call() as ws:
        ws.send_text(PING)
        ws.receive_json()
        if after:
            service.rooms.runs[("office", "weekly")] = after
        else:
            service.rooms.runs.clear()
        assert closed(ws) == 4404
    assert service.written() == service.written(2) == []


def test_an_open_socket_says_that_it_is_there():
    service = Service(alive_sec=0.01)
    service.expect()
    with service.call() as ws:
        while {"alive": "1"} not in service.written():
            ws.send_text(PING)
            ws.receive_json()


def test_names_come_from_the_server_and_only_after_ready(service):
    with service.call("names") as ws:
        assert ws.receive_json() == {"event": "ready"}
        ws.send_text(participant("abcd1234", "  Ada\u202e\n Example "))
        ws.send_text(participant("ef567890", ""))
        ws.send_text(participant("ef567890", "x" * 500))
        ws.send_text(participant("not an id", "Eve"))
        assert closed(ws) == 4400
    assert [e["name"] for e in service.written()] == ["Ada Example", "", "x" * 128]
    assert service.written()[0]["who"] == "abcd1234"


# ---- a meeting that starts because its room began ----

def starting(works: bool = True, spent: bool = True, **declared):
    begun = []

    async def start_room(server, room):
        begun.append((server.server_id, room))
        if works:
            await service.rooms.expect(server.server_id, room, "5:run-a")
        return works or spent

    service = Service(start_room=start_room, **declared)
    return service, begun


def test_a_room_starts_a_meeting_only_where_the_owner_switched_that_on():
    service, begun = starting()
    with service.call(more=f"&meeting={CONFERENCE}") as ws:
        assert closed(ws) == 4404
    assert begun == []

    service, begun = starting(starts_by_itself=True)
    with service.call(more=f"&meeting={CONFERENCE}") as ws:
        ws.send_text(SESSION_END)
        assert closed(ws) == 1000
    assert begun == [("office", "weekly")]
    assert service.written(5)[0]["open"]


def test_a_conference_starts_its_meeting_once():
    """Also when the start was refused for good, or the meeting was stopped: it is not started again by itself."""
    service, begun = starting(works=False, spent=True, starts_by_itself=True)
    for _ in range(3):
        with service.call(more=f"&meeting={CONFERENCE}") as ws:
            assert closed(ws) == 4404
    with service.call() as ws:                                          # no conference to remember
        assert closed(ws) == 4404
    with service.call("names", more=f"&meeting={CONFERENCE}x") as ws:    # names start nothing
        assert closed(ws) == 4404
    assert len(begun) == 1


def test_a_start_that_failed_is_tried_again_by_the_next_connection():
    service, begun = starting(works=False, spent=False, starts_by_itself=True)
    for _ in range(2):
        with service.call(more=f"&meeting={CONFERENCE}") as ws:
            assert closed(ws) == 4404
    assert len(begun) == 2


def test_a_started_meeting_that_was_stopped_is_not_started_again():
    service, begun = starting(starts_by_itself=True)
    with service.call(more=f"&meeting={CONFERENCE}") as ws:
        ws.send_text(SESSION_END)
        assert closed(ws) == 1000
    asyncio.run(service.rooms.forget("office", "weekly", "5:run-a"))
    with service.call(more=f"&meeting={CONFERENCE}") as ws:
        assert closed(ws) == 4404
    assert len(begun) == 1
