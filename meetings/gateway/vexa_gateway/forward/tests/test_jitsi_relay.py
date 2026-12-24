"""A Jitsi server's sockets at the edge: its secret and its room pass, and nothing else a caller sent."""
from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from test_voice_relay import FakeDialer, _client

BEARER = {"authorization": "Bearer a-secret-made-for-this-test"}


@pytest.mark.parametrize("door", ["stream", "names"])
def test_a_server_is_relayed_with_its_secret_and_nothing_else(door):
    dialer = FakeDialer()
    sent = {**BEARER, "x-user-id": "1", "x-vexa-identity": "forged", "x-api-key": "k", "cookie": "a=b"}
    with _client(dialer).websocket_connect(f"/jitsi-bridge/office/{door}?room=a%26meeting%3Db&meeting=c1&user=9",
                                           headers=sent) as ws:
        assert ws.receive_json() == {"type": "ready"}
        ws.send_text('{"type": "stop"}')
        assert ws.receive_json() == {"type": "stopped"}
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_json()
    assert gone.value.code == 1000
    url, headers = dialer.calls[0]
    assert url == f"ws://meeting-api:8080/jitsi-bridge/office/{door}?room=a%26meeting%3Db&meeting=c1"
    assert headers.pop("authorization") == BEARER["authorization"]
    assert len(headers) == 1 and "x-user-id" not in headers and "x-vexa-identity" not in headers


def test_the_edges_own_access_line_has_no_room_in_it():
    """The server writes that line when the socket is accepted, from the address as it stands then."""
    app, lines = _client(FakeDialer()).app, []

    async def server(scope, receive, send):
        async def heard(message):
            if message["type"] == "websocket.accept":
                lines.append(scope["query_string"])
            await send(message)
        await app(scope, receive, heard)

    with TestClient(server).websocket_connect("/jitsi-bridge/office/stream?room=weekly", headers=BEARER) as ws:
        ws.receive_json()
        # Ended by the server: leaving an open socket cancels the app inside the test client.
        ws.send_text('{"type": "stop"}')
        assert ws.receive_json() == {"type": "stopped"}
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_json()
    assert gone.value.code == 1000 and lines == [b""]


@pytest.mark.parametrize("path, headers", [
    ("office/stream?room=a", {}), ("office/stream?room=a", {"authorization": "Basic abc"}),
    ("Office%20/stream?room=a", BEARER), ("office/stream?room=" + "a" * 3000, BEARER),
    ("office/stream?room=a", {"authorization": "Bearer " + "a" * 600})])
def test_what_cannot_be_a_server_is_never_dialled(path, headers):
    dialer = FakeDialer()
    with _client(dialer).websocket_connect(f"/jitsi-bridge/{path}", headers=headers) as ws:
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_text()
    assert gone.value.code == 4401 and dialer.calls == []


def test_a_door_that_is_down_closes_and_the_bridge_tries_again():
    with _client(FakeDialer(fail=True)).websocket_connect("/jitsi-bridge/office/stream?room=a", headers=BEARER) as ws:
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.receive_text()
    assert gone.value.code == 4502
