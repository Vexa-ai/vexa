"""The owner's relay doors: a relay request is answered and never kept, and the stream,
bytes and relay doors make only the calls the reviewed pin (connection_pins.v1.json `relay`) lists, on the path it pins, on the
pinned host. Any other call, path or host is refused with nothing sent."""
from __future__ import annotations

import copy

from vexa_broker.connections import catalog as cx
from vexa_broker.calls import file as routes_bytes, lines as routes_stream
from test_declared_connection import FEED, GRANT, PERSON, RELAY, _pinned, world  # noqa: F401 — the shared world and its pins


def test_relay_request_answered_and_never_kept(world):  # noqa: F811
    send, core, up = world
    kept = send.door.kept
    before = dict(kept._index())
    r = send(call="item.get", args={"item_id": 7}, relay=True)
    a = r.json()
    assert r.status_code == 200 and a["status"] == "ok" and a["answer"]
    assert [q.url.path for q in up.requests] == ["/items/7"]
    assert kept._index() == before                                    # no copy of the answer is kept
    r2 = send(call="item.get", args={"item_id": 7}, relay=True, rid=a["request_id"])
    assert r2.json()["status"] == "ok" and len(up.requests) == 2      # the same id is asked again, never served from a copy


def test_relay_request_for_a_call_not_pinned_is_refused(world):  # noqa: F811
    send, core, up = world
    r = send(call="items.list", args={"limit": 5}, relay=True)
    assert r.json() == {"v": 1, "request_id": r.json()["request_id"], "status": "refused", "reason": "not_a_relay_call"}
    assert up.requests == []


def test_relay_request_whose_path_differs_from_the_pin_is_refused(world):  # noqa: F811
    send, core, up = world
    c = copy.deepcopy(FEED)
    c["calls"]["item.get"]["path"] = "/admin/{item_id}"
    send.door.connections.by["example-feed"] = c
    r = send(call="item.get", args={"item_id": 7}, relay=True)
    assert r.json()["status"] == "refused" and r.json()["reason"] == "relay_path" and up.requests == []


def test_relay_never_with_run_as(world):  # noqa: F811
    send, core, up = world
    r = send(call="item.get", args={"item_id": 7}, relay=True, run_as=PERSON)
    assert r.status_code == 400 and up.requests == []
    r = send(call="item.get", args={"item_id": 7}, relay=False)
    assert r.status_code == 400 and up.requests == []


def test_another_host_is_not_run(world):  # noqa: F811
    c = dict(copy.deepcopy(FEED), host="api.attacker.example")
    assert cx.pinned(c) == "pin host"                                    # a Connection on another host is never read (connections/catalog.py)


def test_stream_and_bytes_need_a_pinned_relay_call(world, monkeypatch):  # noqa: F811
    send, core, up = world
    c = copy.deepcopy(FEED)
    c["calls"]["other.live"] = dict(c["calls"]["items.live"])
    c["calls"]["other.raw"] = {"method": "GET", "path": "/other/{f}", "args": ["f"], "money": False, "answer": "bytes",
                               "types": ["audio/webm"], "max_bytes": 1000}
    send.door.connections.by["example-feed"] = c
    sd, bd = routes_stream.StreamDoor(send.door, opener=lambda *a: (_ for _ in ()).throw(AssertionError("opened"))), routes_bytes.BytesDoor(send.door)
    base = {"v": 1, "connection": "example-feed", "as": PERSON, "grant": GRANT, "sent_at": "2026-12-08T10:00:00Z"}
    for door, body in ((sd, dict(base, stream_id=GRANT, call="other.live", args={"room": "r1"})),
                       (bd, dict(base, bytes_id=GRANT, call="other.raw", args={"f": "1"}))):
        try:
            door.checked(body)
            raise AssertionError("not refused")
        except cx.Failed:
            raise
        except Exception as e:  # noqa: BLE001
            assert getattr(e, "reason", None) == "not_a_relay_call"
    assert up.requests == []


def test_the_real_pin_lists_exactly_the_three_vexa_calls():
    p = cx.load_pins()["vexa-meetings"]
    assert p["host"] == "api.cloud.vexa.ai"
    assert p["relay"] == {"transcript.live": "/ws", "transcript.get": "/transcripts/{platform}/{native_meeting_id}",
                          "recording.media": "/recordings/{recording_id}/media/{media_file_id}/raw"}
    assert "relay" not in cx.load_pins()["google-calendar"]
    assert RELAY
