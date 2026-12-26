"""The MCP tool-list stream (mcp.sse), offline: no database. The tool lists come from a stand-in for
mcp.declared that counts its calls (each one is the LIKE scan over every node the real one runs); the change listener is a stand-in
whose tools_ver the test moves as core/api/records/listener.py does after core_tool_changes says yes. It proves:
  * 50 open streams of one caller cost ONE build, and none more while nothing changes (idle: no database work per stream);
  * one tool change costs ONE rebuild for those 50 streams, and every stream says list_changed within a second;
  * a version move that does not change the list wakes no stream (no event, no fan-out);
  * two callers keep two lists: a change in one's list notifies only that caller's streams, never the other's (no leak);
  * a gone tool's `until` expires the list with no write; while the listener is down each caller key polls, not each stream;
  * (corefast.2) a held stream holds no thread: 300 streams on real sockets leave no thread behind once open, get their keep-alive
    comments and their list_changed from the one hub, and a client that closes is let go.
  python3 core/tests/api/mcp/test_mcp_sse.py"""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.mcp import live_sessions
from core.api.tools import declared_tools
from core.api.tools import tool_list
from core.tests import client
from core.tests.api.stand_in import stand_in
import os, sys, threading, time

from core.tests.api import listen_standin   # the change listener's one stand-in, beside core/api
live_sessions.SSE_PING_S, live_sessions.SSE_GAP_S, live_sessions.SSE_POLL_S, live_sessions.SSE_MAX_S = 0.2, 0.05, 0.3, 30.0

C = client.Checks()


class FakeS:
    AGENT = threading.local()
    V1 = ()                                   # the door table write_args reads (C3a): no door here, so no tool lists the write arguments
    listen = listen_standin.standin()          # the change listener's one stand-in


stand_in(FakeS)
DB = {"ana": {"t1": "one"}, "bob": {"b1": "bee"}}       # caller -> tool name -> description
GONE = {}                                               # caller -> (name, until iso)
CALLS = {"ana": 0, "bob": 0}
LK = threading.Lock()


def fake_declared(me, coll=None):
    with LK: CALLS[me] += 1
    out = {n: ({"kind": "Tool", "name": n, "description": d, "id": n, "rev": 1}, "setup", False) for n, d in DB[me].items()}
    if me in GONE:
        n, until = GONE[me]
        out[n] = ({"kind": "Tool", "name": n, "status": "gone", "use": "t1", "until": until, "id": n, "rev": 2}, "setup", False)
    return out


declared_tools.declared = fake_declared


class FakeHandler:
    def __init__(s): s.buf, s.lk, s.close_connection = [], threading.Lock(), False
    def send_response(s, c): s.code = c
    def send_header(s, *a): pass
    def end_headers(s): pass
    @property
    def wfile(s): return s
    def write(s, b):
        with s.lk: s.buf.append(b)
    def flush(s): pass
    def events(s):
        with s.lk: return sum(b"list_changed" in b for b in s.buf)


def open_streams(me, n):
    hs = [FakeHandler() for _ in range(n)]
    for h in hs: threading.Thread(target=live_sessions.sse, args=(h, me), daemon=True).start()
    return hs


def until(pred, t=3.0):
    end = time.monotonic() + t
    while time.monotonic() < end:
        if pred(): return True
        time.sleep(0.02)
    return pred()


ana = open_streams("ana", 50); bob = open_streams("bob", 5)
until(lambda: all(h.buf for h in ana + bob))
time.sleep(1.5)                                         # idle: pings only
C.add("50 streams of one caller and 5 of another: one build per caller, none more at idle (1.5 s, ~7 pings each)",
      CALLS == {"ana": 1, "bob": 1} and min(len(h.buf) for h in ana) >= 4, (CALLS, min(len(h.buf) for h in ana)))

DB["ana"]["t2"] = "two"; t0 = time.monotonic(); FakeS.listen.L.bump()
ok = until(lambda: all(h.events() == 1 for h in ana), 1.0); dt = time.monotonic() - t0
C.add("a tool lands in ana's list: every one of ana's 50 streams says list_changed within a second", ok, "%.2f s" % dt)
time.sleep(0.3)
C.add("...from ONE rebuild of ana's list (not one per stream)", CALLS["ana"] == 2, CALLS)
C.add("...and bob's streams say nothing: his list did not change (no cross-caller event)", all(h.events() == 0 for h in bob),
      [h.events() for h in bob])
C.add("...bob's list was checked once for that move (once per key, not per stream)", CALLS["bob"] == 2, CALLS)

FakeS.listen.L.bump(); time.sleep(0.5)
C.add("a version move that changes no list: one check per caller, no event on any stream",
      CALLS == {"ana": 3, "bob": 3} and all(h.events() == 1 for h in ana) and all(h.events() == 0 for h in bob), CALLS)

DB["bob"]["b2"] = "bee two"
for _ in range(10): FakeS.listen.L.bump()               # a burst of moves: rebuilt at most once per gap
ok = until(lambda: all(h.events() == 1 for h in bob), 1.0); time.sleep(0.3)
C.add("a burst of 10 moves: bob's streams say list_changed once each, ana's none more", ok and all(h.events() == 1 for h in ana),
      [h.events() for h in bob])
C.add("...and the burst cost a few rebuilds per caller, not 10 x streams", CALLS["bob"] - 3 <= 3 and CALLS["ana"] - 3 <= 3, CALLS)

import datetime
soon = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=1)).isoformat()
GONE["ana"] = ("old", soon); FakeS.listen.L.bump()
ok1 = until(lambda: all(h.events() == 2 for h in ana), 1.0)
ok2 = until(lambda: all(h.events() == 3 for h in ana), 2.5)    # its until passes with no write: the list drops it
C.add("a gone tool is listed, then dropped when its until passes, with no write in between", ok1 and ok2, [h.events() for h in ana[:3]])

del DB["ana"]["t2"]; time.sleep(0.4)                   # a clock moved ana's list with no write (a grant's until passed)
c0 = CALLS["ana"]; late = open_streams("ana", 1)[0]; until(lambda: late.buf)
C.add("a stream opening on a shared list older than MCP_SSE_POLL_S starts from a fresh build", CALLS["ana"] == c0 + 1, CALLS["ana"] - c0)
DB["ana"]["t2"] = "two"; FakeS.listen.L.bump()          # the grant comes back: a write
C.add("...so the change back reaches the late stream too (it would be hidden from a stale start)", until(lambda: late.events() == 1, 1.0), late.events())
ana.append(late)

FakeS.listen.L.up = False; c0 = dict(CALLS); time.sleep(1.0)
n_ana, n_bob = CALLS["ana"] - c0["ana"], CALLS["bob"] - c0["bob"]
C.add("listener down: each caller key polls every MCP_SSE_POLL_S (0.3 s), not each of the 55 streams", 2 <= n_ana <= 5 and 2 <= n_bob <= 5, (n_ana, n_bob))
FakeS.listen.L.up = True

before = len(live_sessions._ENTRIES)
for h in ana + bob: h.write = lambda b: (_ for _ in ()).throw(BrokenPipeError())
until(lambda: not live_sessions._ENTRIES, 2.0)
C.add("closed streams leave no shared list behind", before == 2 and not live_sessions._ENTRIES, (before, len(live_sessions._ENTRIES)))

# corefast.2: real sockets. The handler's thread returns after the handshake; the hub holds the socket.
import socket
class SockHandler(FakeHandler):
    def __init__(s, sock): FakeHandler.__init__(s); s.connection = sock; s._w = sock.makefile("wb", buffering=0)
    @property
    def wfile(s): return s._w
live_sessions.SSE_PING_S = 0.3
pairs = [socket.socketpair() for _ in range(300)]
t_before = threading.active_count()
for a, _b in pairs:
    th = threading.Thread(target=live_sessions.sse, args=(SockHandler(a), "ana"), daemon=True); th.start(); th.join(5)
C.add("300 streams on real sockets: each opening thread returned after the handshake (no thread per held stream)",
      threading.active_count() <= t_before + 1, (t_before, threading.active_count()))
for _a, b in pairs: b.settimeout(3)
got = [b.recv(4096) for a, b in pairs]
time.sleep(0.8)
for _a, b in pairs: b.setblocking(False)
def drain(b):
    out = b""
    try:
        while True:
            x = b.recv(65536)
            if not x: break
            out += x
    except BlockingIOError: pass
    return out
pings = [drain(b) for a, b in pairs]
C.add("...every one got «: open» and keep-alive comments from the hub's one scheduler", all(b": open" in g for g in got) and all(b": ping" in p for p in pings),
      sum(b": ping" in p for p in pings))
DB["ana"]["t9"] = "nine"; FakeS.listen.L.bump()
ok = until(lambda: all(b"list_changed" in drain(b) for a, b in pairs[:1]), 1.5)
time.sleep(0.5); evs = sum(b"list_changed" in drain(b) for a, b in pairs[1:])
C.add("...and a change in the list reaches every socket", ok and evs == len(pairs) - 1, evs)
for _a, b in pairs: b.close()
ok = until(lambda: tool_list.SSE_COUNTS["streams"] <= 0, 3.0)
C.add("clients that close are let go by the hub (no stream, no shared list left)", ok and not live_sessions._ENTRIES, (tool_list.SSE_COUNTS["streams"], len(live_sessions._ENTRIES)))
C.done("mcp sse (offline):")
