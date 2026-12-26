"""The connections bytes door (playback), offline: every refusal answers before anything is
sent on, then one read passes the bytes with its range, its limits apply and its fact is written once per play.
  python3 core/tests/api/connections/test_connections_bytes.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import bytes as connections_bytes
from core.api.connections import calls
from core.api.connections import press
from core.api.connections import reader
from core.api.signin import session
from core.tests.api.stand_in import stand_in
import io, os, sys, threading, types

OWNER, OTHER = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
NODE = "bbbbbbbb-0000-4000-8000-000000000003"
SETTINGS = {"connection": "example-files", "automation": "x", "broker": "y", "bytes_limits": dict(connections_bytes.BYTES_LIMITS),
            "bytes_calls": {"file.raw": {"bind": {"room": "room_id"}, "value": "file_id"}}}
ok = bad = 0
SENT, FACTS = [], []


def check(name, cond):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print("  RED", name)


class Up:
    def __init__(s, data, status=200, headers=None):
        s.data, s.status, s.headers, s.closed = io.BytesIO(data), status, headers or {"Content-Type": "audio/webm"}, False
    def read(s, n): return s.data.read(n)
    def close(s): s.closed = True


class H:
    def __init__(s, path, headers=None, method="GET"):
        s.path, s.command = path, method
        s.headers = {"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "audio", "Cookie": "s=1"}
        s.headers.update(headers or {})
        s.headers = {k: v for k, v in s.headers.items() if v is not None}
        s.status, s.sent, s.hdrs, s.wfile, s.close_connection = None, None, {}, io.BytesIO(), False
    def send(s, st, obj=None, headers=()): s.status, s.sent = st, obj; s.hdrs.update(dict(headers))
    def send_response(s, st): s.status = st
    def send_header(s, k, v): s.hdrs[k] = v
    def end_headers(s): pass


def world(owner=OWNER, me=OWNER, body=None, up=None):
    reader.door_settings = lambda: dict(SETTINGS, bytes_limits=dict(SETTINGS["bytes_limits"]))
    calls.door_session = lambda h: (me, "s", None, None, None) if h.headers.get("Cookie") else None
    reader.node_owner = lambda m, t, d, want_body=False: (owner, "7", {"room_id": "r1"} if body is None else body) if t == NODE else (None, "none")
    calls.record_refusal = lambda p, st: False
    stand_in(types.SimpleNamespace(write=lambda who, ops: FACTS.append((who, ops))))
    def door_bytes(person, conn, call, args, rng, auto, brk):
        SENT.append((person, call, dict(args), rng))
        return (200, up) if up is not None else (200, Up(b"x" * 300000))
    broker.door_bytes = door_bytes


def go(h): press.answer(h, h.command, h.path.split("?")[0], {})


session.strict = lambda h: None
P = "/api/connections/example-files/file.raw/%s/7" % NODE

# ---- refusals: nothing is sent on -----------------------------------------------------------------------------------------------
world()
for name, h, st in [
    ("no Sec-Fetch-Site", H(P, {"Sec-Fetch-Site": None}), 403),
    ("cross-site", H(P, {"Sec-Fetch-Site": "cross-site"}), 403),
    ("same-site is not same-origin", H(P, {"Sec-Fetch-Site": "same-site"}), 403),
    ("a token", H(P, {"Authorization": "Bearer t"}), 403),
    ("as a document", H(P, {"Sec-Fetch-Dest": "document"}), 403),
    ("no Sec-Fetch-Dest", H(P, {"Sec-Fetch-Dest": None}), 403),
    ("no session", H(P, {"Cookie": None}), 401),
    ("a POST", H(P, method="POST"), 405),
    ("an undeclared call", H(P.replace("file.raw", "file.other")), 404),
    ("another connection", H(P.replace("example-files", "other-files")), 404),
    ("a node not the caller's", H(P.replace(NODE, "bbbbbbbb-0000-4000-8000-000000000009")), 404),
    ("two ranges", H(P, {"Range": "bytes=0-1,5-9"}), 416),
    ("a query", H(P + "?x=1"), 404),
]:
    SENT.clear(); go(h)
    check("%s -> %d (got %s)" % (name, st, h.status), h.status == st and SENT == [])
world(owner=OTHER)
SENT.clear(); h = H(P); go(h); check("a shared reader is refused until ruled", h.status == 404 and SENT == [])
world(body={"room_id": True})
SENT.clear(); h = H(P); go(h); check("a node field that is not an id binds nothing", h.status == 404 and SENT == [])

# ---- one read -------------------------------------------------------------------------------------------------------------------
world(up=Up(b"abc" * 1000, 206, {"Content-Type": "audio/webm", "Content-Range": "bytes 0-2999/9000", "Content-Length": "3000",
                                 "Accept-Ranges": "bytes", "X-Secret": "s"}))
SENT.clear(); FACTS.clear(); connections_bytes.PLAYED.clear(); h = H(P, {"Range": "bytes=0-2999"}); go(h)
check("206 passes", h.status == 206 and h.wfile.getvalue() == b"abc" * 1000)
check("args: the node's field plus the value in the path", SENT == [(OWNER, "file.raw", {"room": "r1", "file_id": 7}, "bytes=0-2999")])
check("only the four headers of the far side, plus private no-store and nosniff", "X-Secret" not in h.hdrs and h.hdrs["Content-Range"] == "bytes 0-2999/9000"
      and h.hdrs["Cache-Control"] == "private, no-store" and h.hdrs["X-Content-Type-Options"] == "nosniff")
check("one fact for the play, no bytes in it", len(FACTS) == 1 and FACTS[0][1][0]["node"] == NODE and FACTS[0][1][0]["body"] == {"kind": "read", "door": "connections", "call": "file.raw"})
world(); h = H(P, {"Range": "bytes=3000-5999"}); go(h)
h = H(P, {"Range": "bytes=0-99"}); go(h)
check("later ranges and a seek back to 0 within the window write no second fact", len(FACTS) == 1)
check("the open count goes back to zero", connections_bytes.BYTES_OPEN == {})

# ---- limits -----------------------------------------------------------------------------------------------------------------------
SETTINGS["bytes_limits"]["ceiling"] = 100000
world(); h = H(P); go(h)
check("past the ceiling the stream stops", len(h.wfile.getvalue()) <= 100000)
SETTINGS["bytes_limits"] = dict(connections_bytes.BYTES_LIMITS)
started, let_go = threading.Event(), threading.Event()


class Slow(Up):
    def read(s, n):
        started.set(); let_go.wait(5); return b""


world(up=Slow(b""))
ths = [threading.Thread(target=go, args=(H(P),)) for _ in range(2)]
for t in ths: t.start()
started.wait(5)
import time; time.sleep(0.2)
h3 = H(P); go(h3)
check("a third open read by one person is 429 per_person", h3.status == 429 and h3.sent.get("limit") == "per_person")
let_go.set()
for t in ths: t.join(5)
check("limits are settings: defaults", connections_bytes.bytes_limits(None) == connections_bytes.BYTES_LIMITS and connections_bytes.bytes_limits({"ceiling": 10 ** 12})["ceiling"] == 536870912
      and connections_bytes.bytes_limits({"per_person": 0})["per_person"] == 2)
check("bytes settings: a value arg that is also bound is refused", connections_bytes.bytes_settings({"a": {"bind": {"x": "y"}, "value": "x"}}) == {})
print("connections bytes: %d checked, %d red" % (ok + bad, bad))
sys.exit(1 if bad else 0)
