"""broker.v1 stream calls (calls/lines.py, feed.py), with a made-up Connection and a
fake upstream socket. One socket per (connection, owner, arguments), any number of readers; the opening message is sent and no
message is read; a call not listed as a stream call, or one without a live Grant, opens no socket; no key and no line in a log."""
from __future__ import annotations

import asyncio
import base64
import copy
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone

import pytest
from starlette.responses import StreamingResponse

from conftest import PQ_KEY, pq_header
from vexa_broker.connections import catalog as cx
from vexa_broker.calls import feed, lines as routes_stream
from vexa_broker.store import StoreUnavailable
from test_declared_connection import FEED, GRANT, GRANT_OTHER, KEY, OTHER, PERSON, _pinned, world  # noqa: F401 — the shared world (and its pins)


class FakeSocket:
    def __init__(self, host, path, header, key, log):
        self.host, self.path, self.header, self.key, self.sent, self.inbox, self.closed = host, path, header, key, [], [], False
        log.append(self)

    def send_text(self, text):
        self.sent.append(text)

    def recv(self, timeout):
        if self.inbox:
            return self.inbox.pop(0)
        time.sleep(min(timeout, 0.02))
        return None

    def close(self):
        self.closed = True


@pytest.fixture
def streams(world):  # noqa: F811
    send, core, up = world
    opened: list = []
    sd = routes_stream.StreamDoor(send.door, opener=lambda h, p, hd, k: FakeSocket(h, p, hd, k, opened))
    send.door.stream = sd
    from fastapi.testclient import TestClient
    from vexa_broker.app import create_app
    client = TestClient(create_app(send.door.b, routes="brain", door=send.door))

    def body(call="items.live", args=None, grant=GRANT, person=PERSON, **extra):
        return {"v": 1, "stream_id": str(uuid.uuid4()), "connection": "example-feed", "call": call,
                "args": {"room": "r1"} if args is None else args, "as": person, "grant": grant,
                "sent_at": datetime.now(timezone.utc).isoformat(), **extra}

    def post(b):
        raw = json.dumps(b, separators=(",", ":")).encode()
        sig = base64.urlsafe_b64encode(send.key.sign(raw)).rstrip(b"=").decode()
        return client, raw, {"Brain-Signature": "ed25519=" + sig, "Content-Type": "application/json"}
    return sd, opened, body, post, core


def _wait(cond, s=3.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_fifty_readers_of_one_meeting_use_one_upstream_socket(streams):
    sd, opened, body, post, core = streams
    b = body()
    conn, c = sd.checked(b)
    fs = [sd.open(b, conn, c) for _ in range(50)]
    assert len({id(f) for f in fs}) == 1 and fs[0].readers == 50
    assert _wait(lambda: len(opened) == 1)
    time.sleep(0.2)
    assert len(opened) == 1


def test_two_sets_of_arguments_use_two_sockets(streams):
    sd, opened, body, post, core = streams
    for room in ("r1", "r2", "r1"):
        b = body(args={"room": room})
        sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 2)
    assert sorted(json.loads(s.sent[0])["rooms"][0] for s in opened) == ["r1", "r2"]


def test_two_hundred_feeds_at_once_hold(streams):
    sd, opened, body, post, core = streams
    for i in range(feed.FEEDS_MAX):
        b = body(args={"room": "room-%d" % i})
        sd.open(b, *sd.checked(b))
    assert len(sd.feeds.feeds) == 200
    b = body(args={"room": "one-more"})
    with pytest.raises(feed.Full):
        sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 200, 10)


def test_a_call_not_listed_as_a_stream_call_is_refused(streams):
    sd, opened, body, post, core = streams
    client, raw, h = post(body(call="items.list", args={}))
    r = client.post("/stream", content=raw, headers=h)
    assert r.status_code == 409 and r.json() == {"status": "refused", "reason": "not_a_stream_call"} and opened == []
    client, raw, h = post(body(call="items.gone", args={}))
    assert client.post("/stream", content=raw, headers=h).json()["reason"] == "undeclared_call"


def test_a_stream_call_without_a_live_grant_opens_no_socket(streams):
    sd, opened, body, post, core = streams
    core.states[GRANT] = [{"by": "someone-else", "body": {"kind": "grant", "state": "active", "at": "2026-11-27T00:00:00Z"}}]
    client, raw, h = post(body())
    r = client.post("/stream", content=raw, headers=h)
    assert r.status_code == 409 and r.json()["reason"] == "grant_inactive"
    client, raw, h = post(body(grant=GRANT_OTHER))               # another person's Grant
    assert client.post("/stream", content=raw, headers=h).json()["reason"] == "grant_void"
    time.sleep(0.1)
    assert opened == []


def test_an_unsigned_or_malformed_stream_call_is_refused(streams):
    sd, opened, body, post, core = streams
    client, raw, h = post(body())
    assert client.post("/stream", content=raw, headers={"Brain-Signature": "ed25519=AAAA"}).status_code == 401
    assert client.post("/stream", content=raw).status_code == 401
    b = body(); del b["grant"]
    client, raw, h = post(b)
    assert client.post("/stream", content=raw, headers=h).status_code == 400
    assert opened == []


def test_the_opening_message_is_sent_and_no_message_is_read(streams):
    sd, opened, body, post, core = streams
    client, raw, h = post(body(args={"room": "r\"1"}, after=0))
    msgs = ['{"type":"transcript","text":"hello"}', "not json at all", '{"type":"error"}']

    def feed_and_drop():
        assert _wait(lambda: len(opened) == 1)
        opened[0].inbox.extend(msgs)
        _wait(lambda: any(f.mark >= 3 for f in sd.feeds.feeds.values()))
        time.sleep(3 * feed.TICK)                      # the reader looks once in a TICK; what a dropped feed still had is given to nobody
        for f in list(sd.feeds.feeds.values()):
            sd.feeds._drop(f)
    threading.Thread(target=feed_and_drop, daemon=True).start()
    with client.stream("POST", "/stream", content=raw, headers=h) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-ndjson")
        lines = [json.loads(x) for x in r.iter_lines() if x]
    assert [x["line"] for x in lines] == msgs and [x["mark"] for x in lines] == [1, 2, 3]
    s = opened[0]
    assert s.sent == ['{"action":"subscribe","rooms":["r\\"1"]}']           # sent once; the arguments escaped
    assert s.host == "api.example.test" and s.path == "/ws" and s.header == "X-API-Key" and s.key == KEY


FIRST = [["/type", "subscribed"], ["/rooms/0/id", "{room}"]]


@pytest.fixture
def answered(streams, monkeypatch):
    """the stream call of the shared world, declaring what the answer to its opening message must hold"""
    sd, opened, body, post, core = streams
    checked = sd.checked

    def declared(s):
        conn, c = checked(s)
        return conn, {**c, "first": FIRST}
    monkeypatch.setattr(sd, "checked", declared)
    b = body(args={"room": "4182"})
    f = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 1)
    return sd, opened, f


def _answer(room):
    return json.dumps({"type": "subscribed", "rooms": [{"id": room}]})


def test_nothing_passes_before_the_answer_holds_what_is_declared(answered):
    sd, opened, f = answered
    early = ['{"type":"status","rooms":[{"id":4182}]}', "not json at all", "[" * 100000, '{"type":"error"}', '["subscribed"]']
    opened[0].inbox.extend(early + [_answer(4182), '{"type":"text"}', "not json at all"])
    assert _wait(lambda: f.mark >= 3)
    assert [t for _, t in sd.feeds.after(f, 0, 0)] == [_answer(4182), '{"type":"text"}', "not json at all"]


@pytest.mark.parametrize("other", [_answer(4183), _answer("04182"), _answer(4182.0), _answer(True), _answer(None),
                                   '{"type":"subscribed"}', '{"type":"subscribed","rooms":[]}', '{"type":"subscribed","rooms":"4182"}'])
def test_an_answer_that_holds_something_else_closes_the_socket(answered, other):
    sd, opened, f = answered
    opened[0].inbox.extend([other, _answer(4182), '{"type":"text"}'])
    assert _wait(lambda: opened[0].closed) and f.mark == 0


def test_no_answer_in_time_closes_the_socket_and_each_socket_is_checked_anew(answered, monkeypatch):
    sd, opened, f = answered
    opened[0].inbox.append(_answer("4182"))
    assert _wait(lambda: f.mark == 1)
    monkeypatch.setattr(feed, "ANSWER_SECONDS", 0.3)

    def lost(timeout):
        raise feed.WSError("lost")
    opened[0].recv = lost
    assert _wait(lambda: len(opened) == 2)
    opened[1].inbox.append('{"type":"text"}')
    assert _wait(lambda: opened[1].closed) and f.mark == 1


def test_a_declaration_that_changed_never_joins_the_feed_opened_before(streams):
    sd, opened, body, post, core = streams
    b = body()
    conn, c = sd.checked(b)
    old, new = sd.open(b, conn, c), sd.open(b, conn, {**c, "first": FIRST})
    assert old is not new and old.first is None and new.first == [("/type", "subscribed"), ("/rooms/0/id", "r1")]


def test_an_answer_that_needs_an_argument_left_out_is_refused(streams):
    sd, opened, body, post, core = streams
    b = body(args={})
    conn, c = sd.checked(b)
    with pytest.raises(routes_stream.Refused):
        sd.open(b, conn, {**c, "first": FIRST})
    assert opened == []


@pytest.mark.parametrize("change", [{"first": []}, {"first": {"/type": "subscribed"}}, {"first": [["type", "subscribed"]]},
                                    {"first": [["/type"]]}, {"first": [["/type", None]]}, {"first": [["/type", 1.5]]},
                                    {"first": [["/type", "{gone}"]]}, {"first": [["/type", "x"]] * 9},
                                    {"first": FIRST, "stream": False}])
def test_a_first_that_does_not_fit_is_not_run(change):
    live = FEED["calls"]["items.live"]
    assert cx._call_flags_why({**live, "first": FIRST}) == "" and cx._call_flags_why({**live, **change}) != ""


def test_a_reader_past_a_replay_mark_gets_only_later_lines(streams):
    sd, opened, body, post, core = streams
    b = body()
    f = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 1)
    opened[0].inbox.extend(["a", "b", "c"])
    assert _wait(lambda: f.mark == 3)
    assert sd.feeds.after(f, 1, 0.1) == [(2, "b"), (3, "c")]
    assert sd.feeds.after(f, 3, 0.05) == []


def test_a_feed_whose_grant_stops_checking_is_dropped(streams, monkeypatch):
    sd, opened, body, post, core = streams
    monkeypatch.setattr(feed, "RECHECK_SECONDS", 0.05)
    b = body()
    f = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 1)
    core.states[GRANT] = [{"by": "x", "body": {"kind": "grant", "state": "revoked", "at": "2026-11-27T00:00:00Z"}}] + core.states[GRANT]
    assert _wait(lambda: f.dropped)
    assert sd.feeds.after(f, 0, 0.05) is None


def test_a_feed_whose_store_is_away_for_a_moment_ends_and_the_next_reader_has_a_new_one(streams, monkeypatch):
    sd, opened, body, post, core = streams
    monkeypatch.setattr(feed, "RECHECK_SECONDS", 0.05)
    away = []

    def get(*asked):
        if away:
            raise StoreUnavailable("locked")
        return KEY
    monkeypatch.setattr(sd.door.keys, "get", get)
    b = body()
    f = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 1)
    away.append(True)
    assert _wait(lambda: f.dropped) and opened[0].closed and sd.feeds.feeds == {}
    g = sd.open(b, *sd.checked(b))                                   # still away: it ends too, and nobody waits for it
    assert _wait(lambda: g.dropped)
    away.clear()
    again = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 2) and not again.dropped


def test_who_waits_for_a_line_holds_no_thread(streams):
    """The server has forty threads. Sixty who sit in silent meetings must leave them to all other calls."""
    sd, opened, body, post, core = streams
    b = body()

    async def sixty():
        from starlette.concurrency import run_in_threadpool
        _, raw, h = post(b)
        waiting = [sd.handle(raw, h["Brain-Signature"], h.get("Brain-Signature-PQ", ""))]
        waiting += [StreamingResponse(sd.lines(sd.open(b, *sd.checked(b)), b)) for _ in range(59)]
        lines = [asyncio.ensure_future(r.body_iterator.__anext__()) for r in waiting]
        await asyncio.sleep(0.3)
        assert await asyncio.wait_for(run_in_threadpool(lambda: "answered"), 2) == "answered"
        opened[0].inbox.append("said")
        got = await asyncio.wait_for(asyncio.gather(*lines), 2)
        for r in waiting:
            await r.body_iterator.aclose()
        return got
    assert [json.loads(line) for line in asyncio.run(sixty())] == [{"mark": 1, "line": "said"}] * 60
    assert [f.readers for f in sd.feeds.feeds.values()] == [0]


def test_no_key_and_no_line_is_in_a_log(streams, caplog, capsys):
    sd, opened, body, post, core = streams
    caplog.set_level(logging.DEBUG)
    b = body()
    f = sd.open(b, *sd.checked(b))
    assert _wait(lambda: len(opened) == 1)
    opened[0].inbox.append("secret transcript line")
    assert _wait(lambda: f.mark == 1)
    client, raw, h = post(body(call="items.list", args={}))
    client.post("/stream", content=raw, headers=h)
    out = capsys.readouterr().out + caplog.text
    assert "stream_answered" in out and KEY not in out and "secret transcript line" not in out


def test_require_mode_needs_the_pq_header_on_the_stream_route(streams):
    sd, opened, body, post, core = streams
    sd.door.pq_mode, sd.door.pq_keys = "require", [PQ_KEY.public_key()]
    client, raw, headers = post(body(call="nope"))                   # an undeclared call answers without opening a socket
    assert client.post("/stream", content=raw, headers=headers).status_code == 401
    headers["Brain-Signature-PQ"] = pq_header(raw)
    assert client.post("/stream", content=raw, headers=headers).json()["reason"] == "undeclared_call"


def test_accept_mode_with_a_key_listed_needs_the_pq_header_on_the_stream_route(streams):
    sd, opened, body, post, core = streams
    sd.door.pq_mode, sd.door.pq_keys = "accept", [PQ_KEY.public_key()]
    client, raw, headers = post(body(call="nope"))
    assert client.post("/stream", content=raw, headers=headers).status_code == 401
    headers["Brain-Signature-PQ"] = pq_header(raw)
    assert client.post("/stream", content=raw, headers=headers).json()["reason"] == "undeclared_call"


@pytest.mark.parametrize("auth", ["none", "service"])
def test_a_stream_call_changed_by_an_install_opens_no_socket_whatever_auth_says(streams, auth):
    """the image pin decides, not the body's auth"""
    sd, opened, body, post, core = streams
    conn = copy.deepcopy(sd.door.connections.by["example-feed"])
    conn["auth"] = auth
    conn["calls"]["items.live"]["open"] = conn["calls"]["items.live"]["open"].replace("subscribe", "unsubscribe_all")
    sd.door.connections.by["example-feed"] = conn
    client, raw, h = post(body())
    r = client.post("/stream", content=raw, headers=h)
    assert r.status_code == 409 and r.json()["reason"] == "call_unpinned", r.text
    time.sleep(0.1)
    assert opened == []


def test_a_stream_on_a_connection_whose_pin_is_a_service_opens_no_socket(streams, monkeypatch):
    sd, opened, body, post, core = streams
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS["example-feed"], "service": {}})
    client, raw, h = post(body())
    r = client.post("/stream", content=raw, headers=h)
    assert r.status_code == 409 and r.json()["reason"] == "not_a_person_connection", r.text
    time.sleep(0.1)
    assert opened == []


class _E2EGuard:
    """e2e_account.E2EAccounts.guard's seam: records each call it is shown, refuses the named ones"""

    def __init__(self, refuse=()):
        self.seen, self.refuse = [], set(refuse)

    def guard(self, req):
        from vexa_broker.connections.grants import Refused
        self.seen.append(req["call"])
        if req["call"] in self.refuse:
            raise Refused("e2e_call_refused")


def test_an_end_to_end_grants_allow_list_holds_on_the_stream_route(streams):
    sd, opened, body, post, core = streams
    g = _E2EGuard(refuse={"items.live"})
    sd.door.e2e = g
    client, raw, h = post(body())
    r = client.post("/stream", content=raw, headers=h)
    assert r.status_code == 409 and r.json()["reason"] == "e2e_call_refused" and g.seen == ["items.live"]
    time.sleep(0.1)
    assert opened == []
