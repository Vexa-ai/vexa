"""The owner's relay doors, offline, with a fake broker behind the
worker's real door_request, door_stream, door_bytes and door_grant: a caller with an active Grant streams, calls and reads bytes;
no Grant, an ended, revoked or expired one is refused before anything is sent; one Range passes through; nothing is written.
  python3 core/tests/api/connections/test_connections_own.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api import ports
from core.api.connections import broker
from core.api.connections import calls
from core.api.connections import grants
from core.api.connections import own_services
from core.api.connections import connect_page
from core.api.records import nodes
from core.api.runs import worker
from core.api.signin import session
from core.tests.api.stand_in import stand_in
import datetime, io, json, os, sys, threading, time, types
REAL = {"own_settings": own_services.own_settings, "first_grant": grants.first_grant}   # the real readers, before world() stands them in

ME, OTHER = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
GID, AUTO, BROKER = "cccccccc-0000-4000-8000-000000000003", "dddddddd-0000-4000-8000-000000000004", "eeeeeeee-0000-4000-8000-000000000005"
OWN = {"transcript.live": {"door": "stream", "args": ["platform", "native_meeting_id"]},
       "transcript.get": {"door": "call", "args": ["platform", "native_meeting_id"]},
       "recording.media": {"door": "bytes", "args": ["meeting_id", "media_file_id"]}}
SETTINGS = {"connection": "vexa-meetings", "automation": AUTO, "days": 365, "broker": BROKER, "own_calls": OWN, "own_limits": dict(own_services.OWN_LIMITS)}
ok = bad = 0
MEDIA_TYPE = ["audio/webm"]   # what the fake far side's bytes answer says it is
SENT, WRITES = [], []


def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print("  RED", name)


class H:
    def __init__(s, path, headers=None, method="GET"):
        s.path, s.command = path, method
        s.headers = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "empty", "Cookie": "s=1"}
        s.headers.update(headers or {})
        s.headers = {k: v for k, v in s.headers.items() if v is not None}
        s.status, s.sent, s.hdrs, s.wfile, s.close_connection = None, None, {}, io.BytesIO(), False
    def send(s, st, obj=None, headers=(), **kw): s.status, s.sent = st, obj; s.hdrs.update(dict(headers))
    def send_response(s, st): s.status = st
    def send_header(s, k, v): s.hdrs[k] = v
    def end_headers(s): pass


# ---- the fake broker: what the worker's signed POSTs reach -------------------------------------------------------------------------
FRAMES = ['{"type":"transcript.mutable","meeting":{"id":7},"payload":{"segments":[{"text":"hello, world","speaker":"A"}]}}',
          '{"type":"meeting.status","payload":{"status":"active"}}', 'two\nlines']


class Answer(io.BytesIO):
    def __enter__(s): return s
    def __exit__(s, *a): s.close()


class Lines:
    def __init__(s, lines, hold=None): s.lines, s.hold, s.closed = lines, hold, False
    def __iter__(s):
        for x in s.lines: yield x
        if s.hold: s.hold.wait(5)
    def close(s): s.closed = True


class Media:
    def __init__(s, data, status, headers): s.data, s.status, s.headers = io.BytesIO(data), status, headers
    def read(s, n): return s.data.read(n)
    def close(s): pass


HOLD = [None]


class Opener:
    def open(s, r, timeout=None):
        path, body = r
        if path == "/request":
            return Answer(json.dumps({"v": 1, "request_id": body["request_id"], "status": "ok",
                                      "answer": {"segments": [{"text": "hello"}]}}).encode())
        if path == "/stream":
            return Lines([(json.dumps({"mark": i + 1, "line": f}) + "\n").encode() for i, f in enumerate(FRAMES)], HOLD[0])
        if path == "/bytes":
            rng = body.get("range")
            return Media(b"abc" * 1000, 206 if rng else 200, {"Content-Type": MEDIA_TYPE[0], "Content-Range": "bytes 0-2999/9000",
                                                              "Content-Length": "3000", "Accept-Ranges": "bytes", "X-Upstream": "s"})
        raise AssertionError(path)


def signed(path, body):
    SENT.append((path, body)); return (path, body)


GRANT = [None]


def grant(ended=None, state="active", expires="2027-06-01T00:00:00Z", by=ME):
    return {"body": json.dumps({"kind": "Grant", "connection": "vexa-meetings", "person": ME, "automation": AUTO, "expires": expires}),
            "by": by, "at": datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc), "ended": ended,
            "facts": [{"body": {"kind": "grant", "state": state}, "by": BROKER}]}


def world(me=ME, g="ok", settings=None):
    s = dict(SETTINGS, **(settings or {}))
    grants.first_grant = lambda: {k: s[k] for k in ("connection", "automation", "days", "broker")}
    own_services.own_settings = lambda: dict(s, own_limits=dict(s["own_limits"]))
    calls.door_session = lambda h: (me, "s", None, None, None) if h.headers.get("Cookie") else None
    stand_in(types.SimpleNamespace(write=lambda *a, **k: WRITES.append(a), tx=lambda *a, **k: WRITES.append(("tx",) + a), long_lived=lambda: None, unheld=lambda h: None))
    GRANT[0] = grant() if g == "ok" else g
    stand_in(types.SimpleNamespace(erased=lambda p: False, stopped=lambda p: False, seedkeys=types.SimpleNamespace(OPERATOR="op"),
                                write=lambda *a, **k: WRITES.append(a)))
    grants.grant_of = lambda person, conn, auto: GID
    nodes.node_or_none = lambda caller, nid, kinds=None: GRANT[0] if nid == GID else None
    broker.signed = signed; ports.instead(broker=Opener())


def go(h): connect_page.answer(h, h.command, h.path.split("?")[0], {})


session.strict = lambda h: None
PS = "/api/connections/vexa-meetings/stream/transcript.live/google_meet/abc-defg-hij"
PC = "/api/connections/vexa-meetings/call/transcript.get/google_meet/abc-defg-hij"
PB = "/api/connections/vexa-meetings/bytes/recording.media/7/42"

# ---- a caller with an active Grant ------------------------------------------------------------------------------------------------
world(); SENT.clear(); WRITES.clear()
h = H(PC); go(h)
check("call: 200 with the far side's answer", h.status == 200 and h.sent == {"status": "ok", "answer": {"segments": [{"text": "hello"}]}})
b = SENT[0][1] if SENT else {}
check("call: one broker.v1 request, relay, as the caller under their own Grant, no run_as",
      [p for p, _ in SENT] == ["/request"] and b.get("relay") is True and b.get("as") == ME and b.get("grant") == GID and "run_as" not in b
      and b.get("call") == "transcript.get" and b.get("args") == {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
check("call: no-store", h.hdrs.get("Cache-Control") == "private, no-store")
SENT.clear(); h = H(PS, {"Last-Event-ID": "12"}); go(h)
out = h.wfile.getvalue().decode()
check("stream: 200 text/event-stream", h.status == 200 and h.hdrs.get("Content-Type") == "text/event-stream")
evs = [e for e in out.split("\n\n") if e]
got = ["\n".join(l[6:] for l in e.split("\n") if l.startswith("data: ")) for e in evs]
check("stream: every frame passed through unchanged, one event each", got == FRAMES)
check("stream: each event carries its mark as id", [e.split("\n")[0] for e in evs] == ["id: 1", "id: 2", "id: 3"])
b = SENT[0][1] if SENT else {}
check("stream: one broker.v1 stream as the caller, resumed after Last-Event-ID",
      [p for p, _ in SENT] == ["/stream"] and b.get("as") == ME and b.get("grant") == GID and b.get("after") == 12
      and b.get("args") == {"platform": "google_meet", "native_meeting_id": "abc-defg-hij"})
SENT.clear(); h = H(PB, {"Range": "bytes=0-2999", "Sec-Fetch-Dest": "audio"}); go(h)
check("bytes: 206 and the bytes", h.status == 206 and h.wfile.getvalue() == b"abc" * 1000)
b = SENT[0][1] if SENT else {}
check("bytes: the Range passes through", [p for p, _ in SENT] == ["/bytes"] and b.get("range") == "bytes=0-2999"
      and b.get("args") == {"meeting_id": "7", "media_file_id": "42"} and b.get("as") == ME)
check("bytes: Content-Range back, no other header of the far side", h.hdrs.get("Content-Range") == "bytes 0-2999/9000"
      and "X-Upstream" not in h.hdrs and h.hdrs.get("Cache-Control") == "private, no-store")
check("bytes: the far side's media type", h.hdrs.get("Content-Type") == "audio/webm")
for far, want in (("text/html; charset=utf-8", "application/octet-stream"), ("image/svg+xml", "application/octet-stream"),
                  ("Video/MP4; codecs=avc1", "video/mp4"), ("", "application/octet-stream")):
    MEDIA_TYPE[0] = far; h = H(PB, {"Sec-Fetch-Dest": "audio"}); go(h)
    check("bytes: far side %r -> Content-Type %s" % (far, want), h.status == 200 and h.hdrs.get("Content-Type") == want)
MEDIA_TYPE[0] = "audio/webm"
SENT.clear(); h = H(PB, {"Sec-Fetch-Dest": "audio"}); go(h)
check("bytes: no Range, none sent", h.status == 200 and "range" not in (SENT[0][1] if SENT else {"range": 1}))
check("nothing is written: no node, no fact, no transaction", WRITES == [])

# ---- no Grant, or one that does not hold: refused before anything is sent ----------------------------------------------------------
for name, g in [("no Grant", None), ("an ended Grant", grant(ended="2026-12-08T10:00:00Z")), ("a revoked Grant", grant(state="revoked")),
                ("an expired Grant", grant(expires="2026-12-01T00:00:00Z")), ("a Grant not yet active", grant(state="pending")),
                ("another person's Grant", grant(by=OTHER))]:
    for path, hd in ((PC, {}), (PS, {}), (PB, {"Sec-Fetch-Dest": "audio"})):
        world(g=g); SENT.clear(); h = H(path, hd); go(h)
        check("%s: %s -> 409, nothing sent (got %s)" % (name, path.split("/")[4], h.status), h.status == 409 and SENT == [])

# ---- every other refusal answers before anything is sent ----------------------------------------------------------------------------
world()
for name, h, st in [
    ("no Sec-Fetch-Site", H(PC, {"Sec-Fetch-Site": None}), 403),
    ("cross-site", H(PS, {"Sec-Fetch-Site": "cross-site"}), 403),
    ("a token", H(PC, {"Authorization": "Bearer t"}), 403),
    ("as a document", H(PS, {"Sec-Fetch-Dest": "document"}), 403),
    ("no session", H(PB, {"Cookie": None}), 401),
    ("a POST", H(PC, method="POST"), 405),
    ("a call the settings do not name", H(PC.replace("transcript.get", "meetings.list")), 404),
    ("a call at another door", H(PC.replace("/call/", "/stream/")), 404),
    ("a bytes call at the call door", H(PB.replace("/bytes/", "/call/")), 404),
    ("too few values", H(PC.rsplit("/", 1)[0]), 404),
    ("too many values", H(PC + "/x"), 404),
    ("another connection", H(PC.replace("vexa-meetings", "other-meetings")), 404),
    ("a query", H(PC + "?x=1"), 404),
    ("two ranges", H(PB, {"Range": "bytes=0-1,5-9", "Sec-Fetch-Dest": "audio"}), 416),
]:
    SENT.clear(); go(h)
    check("%s -> %d (got %s)" % (name, st, h.status), h.status == st and SENT == [])
world(settings={"own_calls": {}})
SENT.clear(); h = H(PC); go(h); check("no own_calls in the settings: no such path", h.status == 404 and SENT == [])

# ---- limits: at most 4 open streams per person -------------------------------------------------------------------------------------
world(); HOLD[0] = threading.Event()
ths = [threading.Thread(target=go, args=(H(PS),)) for _ in range(4)]
for t in ths: t.start()
deadline = time.time() + 5
while time.time() < deadline and own_services.OWN_OPEN.get((ME, "stream"), 0) < 4: time.sleep(0.02)
SENT.clear(); h5 = H(PS); go(h5)
check("a fifth open stream is 429 streams_per_person, nothing sent", h5.status == 429 and h5.sent.get("limit") == "streams_per_person" and SENT == [])
world(me=OTHER, g=grant(by=OTHER)); nodes.node_or_none = lambda caller, nid, kinds=None: dict(grant(by=OTHER), body=json.dumps({"kind": "Grant", "connection": "vexa-meetings", "person": OTHER, "automation": AUTO, "expires": "2027-06-01T00:00:00Z"}))
h6 = H(PC); go(h6); check("another person is not held by the first one's streams", h6.status == 200)
HOLD[0].set()
for t in ths: t.join(5)
HOLD[0] = None
check("the open count goes back to zero", own_services.OWN_OPEN == {})
check("limits are settings: defaults", own_services.own_limits(None) == own_services.OWN_LIMITS and own_services.own_limits({"ceiling": 10 ** 12})["ceiling"] == 536870912
      and own_services.own_limits({"streams_per_person": 0})["streams_per_person"] == 4)
check("own_calls: an unknown door, a repeated arg or no args is refused", own_services.own_calls({"a": {"door": "ws", "args": ["x"]}}) == {}
      and own_services.own_calls({"a": {"door": "call", "args": ["x", "x"]}}) == {} and own_services.own_calls({"a": {"door": "call", "args": []}}) == {})
check("nothing written in the whole run", WRITES == [])

# ---- the REAL own_settings, read from the declaration account.first_grant (step 54: no operator settings) ----------------
own_services.own_settings, grants.first_grant = REAL["own_settings"], REAL["first_grant"]


BROKER_OK, ASKED = [True], []        # what core_broker_ok answers; every (reader, query, args) the broker check sent


class Tx:
    def __init__(s, who): s.who = who
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def execute(s, q, args=()):
        ASKED.append((s.who, q, args))
        return types.SimpleNamespace(fetchone=lambda: (BROKER_OK[0],) if "core_broker_ok(" in q else (None, None))


def declared_world(fg):
    stand_in(types.SimpleNamespace(declared=lambda: {"account.first_grant": fg} if fg is not None else {},
                                       core_setting=lambda k: BROKER if k == "broker_identity" else None, tx=lambda who: Tx(who),
                                       settings=lambda: (_ for _ in ()).throw(AssertionError("operator settings read")),
                                       ALL="all", write=lambda *a, **k: WRITES.append(a), long_lived=lambda: None, unheld=lambda h: None))


FG = {"connection": "vexa-meetings", "automation": AUTO, "days": 365}
declared_world(dict(FG, own_calls=OWN, own_limits={"streams_per_person": 2, "ceiling": 10 ** 12}))
got = own_services.own_settings()
check("real own_settings: the declaration's own_calls and own_limits, no operator settings read",
      got is not None and got["connection"] == "vexa-meetings" and got["broker"] == BROKER and got["own_calls"] == OWN
      and got["own_limits"] == dict(own_services.OWN_LIMITS, streams_per_person=2, ceiling=536870912))
declared_world(dict(FG))
got = own_services.own_settings()
check("real own_settings: no own_calls or own_limits declared -> no calls, the default limits",
      got is not None and got["own_calls"] == {} and got["own_limits"] == own_services.OWN_LIMITS)
declared_world(dict(FG, own_calls={"x": {"door": "ws", "args": ["a"]}}, own_limits={"stream_seconds": 0}))
got = own_services.own_settings()
check("real own_settings: a malformed value falls back (no calls, the default limit)", got["own_calls"] == {} and got["own_limits"] == own_services.OWN_LIMITS)
declared_world(None)
check("real own_settings: no account.first_grant declared -> None (the doors answer no such path)", own_services.own_settings() is None)
world(); own_services.own_settings, grants.first_grant = REAL["own_settings"], REAL["first_grant"]
declared_world(dict(FG, own_calls=OWN))
SENT.clear(); h = H(PC); go(h)
check("the call door through the real own_settings: 200, one relay request", h.status == 200 and [p for p, _ in SENT] == ["/request"])
check("nothing written through the real readers either", WRITES == [])

# ---- the broker's identity: the one strict check (core_broker_ok), on every read and in the worker -------------------------------
declared_world(dict(FG, own_calls=OWN)); BROKER_OK[0] = True; ASKED.clear()
got = grants.first_grant()
check("one broker_ok: the strict one (core_broker_ok), read as «all» through the server",
      open(calls.__file__).read().count("\ndef broker_ok") == 1 and got is not None and got["broker"] == BROKER
      and ASKED and all(w == "all" and "core_broker_ok(" in q and args == (BROKER,) for w, q, args in ASKED))
BROKER_OK[0] = False; ASKED.clear()
check("a broker identity core_broker_ok refuses is no broker: broker_identity, first_grant and own_settings are None",
      calls.broker_identity_now() is None and grants.first_grant() is None and own_services.own_settings() is None and ASKED)
SENT.clear(); h = H(PC); go(h)
check("the call door with a refused broker identity: no such door, nothing sent", h.status == 404 and SENT == [])
BROKER_OK[0] = True
for refused in (False, True):
    stand_in(types.SimpleNamespace(core_setting={"worker_on": False, "broker_identity": BROKER}.get, seedkeys=types.SimpleNamespace(key_id=lambda o, k: k)))
    calls.broker_ok = calls.broker_ok_now = lambda b, r=refused: not r and b == BROKER
    w = worker.Worker("ffffffff-0000-4000-8000-00000000000a"); w.on()
    check("the worker's copy of broker_identity goes through core_broker_ok (%s)" % ("refused: none" if refused else "ok: kept"),
          w.vals.get("broker_identity") == (None if refused else BROKER))
check("nothing written by the broker checks", WRITES == [])
print("connections own relay: %d checked, %d red" % (ok + bad, bad))
sys.exit(1 if bad else 0)
