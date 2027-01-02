"""broker.v1 bytes calls (calls/file.py, declared_call.open_bytes; playback, 29 Nov 2026), with a made-up Connection and a fake
service. Refusals first, then the stream: the caller can only name a file the bound call's answer names; the taken value is never
the caller's; types and max_bytes hold; Range passes through; no key in a header passed on or a log."""
from __future__ import annotations

import base64
import copy
import json
import logging
import uuid
from datetime import datetime, timezone

import httpx
import pytest

from conftest import PQ_KEY, pq_header
from vexa_broker.connections import catalog as connections, catalog as cx
from vexa_broker.calls import declared_call, file as routes_bytes
from test_declared_connection import FEED, GRANT, GRANT_OTHER, KEY, OTHER, PERSON, _pinned, world  # noqa: F401 — the shared world (and its pins)

AUDIO = bytes(range(256)) * 1024          # 256 KiB


def files_conn(**over):
    c = copy.deepcopy(FEED)
    raw = {"method": "GET", "path": "/files/{rec}/{file_id}/raw", "args": ["room", "file_id", "rec"], "money": False,
           "answer": "bytes", "types": ["audio/webm", "audio/ogg"], "max_bytes": 1 << 20,
           "bind": {"file_id": {"call": "room.get", "at": "data.recs.files.id", "take": {"rec": "data.recs.id"}}}}
    raw.update(over)
    c["calls"]["room.get"] = {"method": "GET", "path": "/rooms/{room}", "args": ["room"], "money": False,
                              "keep": ["data.recs.id", "data.recs.files.id"]}
    c["calls"]["file.raw"] = raw
    return c


@pytest.fixture
def files(world, monkeypatch):  # noqa: F811
    send, core, up = world
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        p = request.url.path
        if p == "/rooms/r1":
            return httpx.Response(200, json={"data": {"recs": [{"id": 70, "files": [{"id": 7}, {"id": 8}]}, {"id": 90, "files": [{"id": 9}]}]}})
        if p == "/rooms/r2":
            return httpx.Response(200, json={"data": {"recs": [{"id": 20, "files": [{"id": 2}]}]}})
        if p.startswith("/files/"):
            ct = up_type.get(p, "audio/webm")
            rng = request.headers.get("range")
            if rng:
                a, b = rng[6:].split("-"); a = int(a); b = int(b) if b else len(AUDIO) - 1
                return httpx.Response(206, content=AUDIO[a:b + 1], headers={"Content-Type": ct, "Content-Range": "bytes %d-%d/%d" % (a, b, len(AUDIO)),
                                                                             "Accept-Ranges": "bytes", "X-Secret": "upstream"})
            return httpx.Response(200, content=AUDIO, headers={"Content-Type": ct + "; codecs=opus", "Accept-Ranges": "bytes"})
        return httpx.Response(404)
    up_type: dict = {}
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(handler))
    send.door.connections.by["example-feed"] = files_conn()
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS["example-feed"], "calls": {c: cx.digest(d) for c, d in send.door.connections.by["example-feed"]["calls"].items()}})   # its calls pinned
    bd = routes_bytes.BytesDoor(send.door)
    send.door.bytes = bd
    from fastapi.testclient import TestClient
    from vexa_broker.app import create_app
    client = TestClient(create_app(send.door.b, routes="brain", door=send.door))

    def post(args=None, grant=GRANT, person=PERSON, call="file.raw", rng=None, pq=False, **extra):
        b = {"v": 1, "bytes_id": str(uuid.uuid4()), "connection": "example-feed", "call": call,
             "args": {"room": "r1", "file_id": 7} if args is None else args, "as": person, "grant": grant,
             "sent_at": datetime.now(timezone.utc).isoformat(), **extra}
        if rng:
            b["range"] = rng
        raw = json.dumps(b, separators=(",", ":")).encode()
        sig = base64.urlsafe_b64encode(send.key.sign(raw)).rstrip(b"=").decode()
        return client.post("/bytes", content=raw, headers={"Brain-Signature": "ed25519=" + sig, "Content-Type": "application/json",
                                                           **({"Brain-Signature-PQ": pq_header(raw)} if pq else {})})
    return post, seen, up_type, bd, send


def raw_paths(seen):
    return [r.url.path for r in seen if r.url.path.startswith("/files/")]


# ---- refusals: nothing reaches the file ----------------------------------------------------------------------------------------
def test_a_bad_signature_is_401_and_nothing_is_sent(files):
    post, seen, *_ = files
    r = post()
    assert r.status_code == 200
    from fastapi.testclient import TestClient  # noqa: F401
    seen.clear()
    send = files[4]
    from vexa_broker.app import create_app
    from fastapi.testclient import TestClient as TC
    c = TC(create_app(send.door.b, routes="brain", door=send.door))
    assert c.post("/bytes", content=b"{}", headers={"Brain-Signature": "ed25519=AAAA"}).status_code == 401 and seen == []


def test_a_file_the_bound_answer_does_not_name_is_refused(files):
    post, seen, *_ = files
    r = post(args={"room": "r1", "file_id": 2})                 # file 2 is room r2's, not r1's
    assert r.status_code == 409 and r.json() == {"status": "refused", "reason": "not_bound"} and raw_paths(seen) == []


def test_the_taken_value_is_never_the_callers(files):
    post, seen, *_ = files
    r = post(args={"room": "r1", "file_id": 7, "rec": 20})
    assert r.status_code == 409 and r.json()["reason"] == "undeclared_argument" and seen == []


def test_a_json_call_is_not_a_bytes_call_and_a_bytes_call_is_not_a_request(files):
    post, seen, up_type, bd, send = files
    assert post(call="room.get", args={"room": "r1"}).json()["reason"] == "not_a_bytes_call"
    with pytest.raises(declared_call.Refused):
        declared_call.call(send.door.connections.get("example-feed"), "file.raw", {"room": "r1", "file_id": 7, "rec": 70}, KEY)


def test_a_wrong_content_type_passes_nothing(files):
    post, seen, up_type, *_ = files
    up_type["/files/70/7/raw"] = "text/html"
    r = post()
    assert r.status_code == 503 and r.json()["reason"] == "provider_bad_answer" and b"<" not in r.content


def test_over_max_bytes_by_length_is_refused_before_a_byte(files):
    post, seen, up_type, bd, send = files
    send.door.connections.by["example-feed"] = files_conn(max_bytes=1000)
    cx.PINS["example-feed"]["calls"].update({c: cx.digest(d) for c, d in send.door.connections.by["example-feed"]["calls"].items()})   # the fixture's own pin
    r = post()
    assert r.status_code == 409 and r.json()["reason"] == "answer_too_large"


def test_another_persons_grant_is_refused(files):
    post, seen, *_ = files
    r = post(grant=GRANT_OTHER)
    assert r.status_code == 409 and raw_paths(seen) == []


def test_a_connection_that_declares_a_bytes_call_badly_does_not_fit():
    assert connections.fits(files_conn()) == ""
    assert connections.fits(files_conn(keep=["x"])) == "call answer"
    assert connections.fits(files_conn(types=["audio/webm; codecs=opus"])) == "call types"
    assert connections.fits(files_conn(max_bytes=536870913)) == "call max_bytes"
    assert connections.fits(files_conn(bind={"file_id": {"call": "nope", "at": "a"}})) == "call bind"
    plain = copy.deepcopy(FEED); plain["calls"]["items.list"]["types"] = ["audio/webm"]
    assert connections.fits(plain) == "call answer"


# ---- the stream ------------------------------------------------------------------------------------------------------------------
def test_the_whole_file_passes_with_its_type_and_no_service_header(files, caplog):
    post, seen, *_ = files
    with caplog.at_level(logging.DEBUG):
        r = post()
    assert r.status_code == 200 and r.content == AUDIO and r.headers["content-type"] == "audio/webm"
    assert raw_paths(seen) == ["/files/70/7/raw"]                # rec 70 taken from the item that matched
    assert "x-secret" not in r.headers and KEY not in caplog.text and KEY not in json.dumps(dict(r.headers))
    assert seen[-1].headers["x-api-key"] == KEY
    assert seen[-1].url.query == b""                              # an arg only a bind uses (room) is never sent with the file


def test_a_range_passes_through(files):
    post, seen, *_ = files
    r = post(rng="bytes=1024-2047")
    assert r.status_code == 206 and r.content == AUDIO[1024:2048] and r.headers["content-range"] == "bytes 1024-2047/%d" % len(AUDIO)
    assert [x.headers.get("range") for x in seen if x.url.path.startswith("/files/")] == ["bytes=1024-2047"]


def test_the_ranges_of_one_play_check_the_bind_once(files):
    post, seen, *_ = files
    for a in range(0, 8192, 1024):
        assert post(rng="bytes=%d-%d" % (a, a + 1023)).status_code == 206
    assert [r.url.path for r in seen].count("/rooms/r1") == 1


@pytest.mark.parametrize("breaks, max_bytes, reason", [(True, 1 << 20, "provider_unavailable"), (False, 100000, "answer_too_large"), (False, 1 << 20, None)])
def test_a_file_without_a_length_that_is_not_whole_does_not_end_like_one(files, monkeypatch, breaks, max_bytes, reason):
    """the service said no length, so only an error while it runs tells half a file from a whole one"""
    def sends():
        yield AUDIO[:65536]
        if breaks:
            raise httpx.RemoteProtocolError("peer closed connection without sending complete message body")
        yield AUDIO[65536:]
    monkeypatch.setattr(declared_call, "TRANSPORT", httpx.MockTransport(lambda request: httpx.Response(200, content=sends(), headers={"Content-Type": "audio/webm"})))
    conn = files_conn(max_bytes=max_bytes)
    cx.PINS["example-feed"]["calls"].update({c: cx.digest(d) for c, d in conn["calls"].items()})   # the fixture's own pin
    status, headers, body = declared_call.open_bytes(conn, "file.raw", {"room": "r1", "file_id": 7, "rec": 70}, KEY, None)
    assert status == 200 and "Content-Length" not in headers
    if reason is None:
        assert b"".join(body) == AUDIO
        return
    with pytest.raises((declared_call.Refused, declared_call.Failed)) as no:
        list(body)
    assert no.value.reason == reason


def test_found_takes_from_the_item_that_matched():
    a = {"data": {"recs": [{"id": 70, "files": [{"id": 7}]}, {"id": 90, "files": [{"id": 9}]}]}}
    assert routes_bytes.found(a, "data.recs.files.id", 9, {"rec": "data.recs.id"}) == {"rec": 90}
    assert routes_bytes.found(a, "data.recs.files.id", "7", {"rec": "data.recs.id"}) == {"rec": 70}
    assert routes_bytes.found(a, "data.recs.files.id", 3, {}) is None
    assert routes_bytes.found(a, "data.recs.files.id", True, {}) is None


def test_require_mode_needs_the_pq_header_on_the_bytes_route(files):
    post, seen, up_type, bd, send = files
    send.door.pq_mode, send.door.pq_keys = "require", [PQ_KEY.public_key()]
    assert post().status_code == 401 and post(pq=True).status_code == 200


def test_accept_mode_with_a_key_listed_needs_the_pq_header_on_the_bytes_route(files):
    post, seen, up_type, bd, send = files
    send.door.pq_mode, send.door.pq_keys = "accept", []
    assert post().status_code == 200                                   # no key listed: Ed25519 alone, as before
    send.door.pq_keys = [PQ_KEY.public_key()]
    assert post().status_code == 401 and post(pq=True).status_code == 200


@pytest.mark.parametrize("auth", ["none", "service"])
def test_a_bind_call_an_install_adds_is_refused_whatever_auth_says_and_nothing_is_sent(files, auth):
    """the image pin decides, not the body's auth: a bind to an unpinned call sends no key"""
    post, seen, up_type, bd, send = files
    conn = files_conn(bind={"file_id": {"call": "wipe", "at": "x"}})
    conn["calls"]["wipe"] = {"method": "DELETE", "path": "/rooms/{room}", "args": ["room"], "money": False, "keep": ["x"]}
    conn["auth"] = auth
    send.door.connections.by["example-feed"] = conn
    cx.PINS["example-feed"]["calls"]["file.raw"] = cx.digest(conn["calls"]["file.raw"])   # the bytes call itself pinned; its bind not
    r = post()
    assert r.status_code == 409 and r.json()["reason"] == "call_unpinned", r.text
    assert seen == []


def test_bytes_on_a_connection_whose_pin_is_a_service_send_nothing(files, monkeypatch):
    post, seen, up_type, bd, send = files
    monkeypatch.setitem(cx.PINS, "example-feed", {**cx.PINS["example-feed"], "service": {}})
    r = post()
    assert r.status_code == 409 and r.json()["reason"] == "not_a_person_connection", r.text
    assert seen == []


class _E2EGuard:
    """e2e_account.E2EAccounts.guard's seam: records each call it is shown, refuses the named ones"""

    def __init__(self, refuse=()):
        self.seen, self.refuse = [], set(refuse)

    def guard(self, req):
        from vexa_broker.connections.grants import Refused
        self.seen.append(req["call"])
        if req["call"] in self.refuse:
            raise Refused("e2e_call_refused")


@pytest.mark.parametrize("refused", ["file.raw", "room.get"])
def test_an_end_to_end_grants_allow_list_holds_for_the_call_and_its_bind_calls(files, refused):
    post, seen, up_type, bd, send = files
    g = _E2EGuard(refuse={refused})
    bd.door.e2e = g
    r = post()
    assert r.status_code == 409 and r.json()["reason"] == "e2e_call_refused" and seen == []
    assert "file.raw" in g.seen and (refused == "file.raw" or "room.get" in g.seen)
