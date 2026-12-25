"""A Jitsi server's sockets at the edge: its secret and its room pass, and nothing else a caller sent."""
from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from test_voice_relay import FakeDialer, _client
from conftest import VALID_KEY, FakeAuthorizer, FakeDownstream, FakeRedis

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



@pytest.mark.parametrize("path, headers, event", [
    ("/jitsi-bridge/office/stream?room=a", BEARER, "jitsi_bridge_upstream_unreachable"),
    ("/voice-notes/vn-abc/stream", {"x-api-key": VALID_KEY}, "voice_note_upstream_unreachable")])
@pytest.mark.parametrize("status", [404, 403])
def test_a_door_that_refuses_the_upgrade_closes_like_one_that_is_down(path, headers, event, status):
    """A meeting-api that answers the upgrade with an HTTP status (no such route, a refused identity), dialled by the
    real client: the socket closes 4502 and the log keeps the status."""
    from http import HTTPStatus
    from threading import Thread

    from websockets.sync.server import serve

    from vexa_gateway import create_app
    from vexa_gateway.adapters import WebsocketsDialer
    from vexa_gateway.logs import capture

    lines: list = []
    with serve(lambda _: None, "127.0.0.1", 0,
               process_request=lambda conn, _: conn.respond(HTTPStatus(status), "refused\n")) as upstream:
        Thread(target=upstream.serve_forever, daemon=True).start()
        port = upstream.socket.getsockname()[1]
        app = create_app(FakeAuthorizer(), FakeDownstream(), FakeRedis(),
                         meeting_api_url=f"http://127.0.0.1:{port}", voice_note_dialer=WebsocketsDialer())
        capture(lines)
        try:
            with TestClient(app).websocket_connect(path, headers=headers) as ws:
                with pytest.raises(WebSocketDisconnect) as gone:
                    while True:
                        ws.receive_text()
        finally:
            capture(None)
            upstream.shutdown()
    assert gone.value.code == 4502
    logged = [line for line in lines if line["event"] == event]
    assert logged and logged[0]["fields"]["status"] == status
