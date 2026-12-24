"""Readers that wait for a change hold no thread (core/api/server/waiting.py), over real sockets and without a database: the change
listener is not started, the test wakes it, and a look reads a list kept here."""

import json
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "..")))
os.environ["BRAIN_STREAM_READERS"] = "4"

from core.api.records import changes
from core.api.records import listener
from core.api.request import context
from core.api.request import time_bound
from core.api.server import app
from core.api.server import counters
from core.api.server import handler
from core.api.server import waiting
from core.tests import client

C = client.Checks()
SEEN: dict = {}             # node -> its events
LOOKS: list = []            # (caller on the thread, reader)
LINES: list = []            # the log's (call, status)
RAISE = [False]


class Req(handler.H):
    def caller(s, *a, **k):
        context.AGENT.v = s.headers.get("X-Who"); return context.AGENT.v


class Seal:
    def seal(s, what, d): return json.dumps(d)
    def open(s, what, t): return json.loads(t)


def look(r):
    LOOKS.append((context.AGENT.v, r.caller)); r.read_at = time.monotonic()
    if RAISE[0]: raise RuntimeError("the database is away")
    ev = [e for n in r.nodes for e in SEEN.get(str(n), [])][r.at["after"]:]
    r.at["after"] += len(ev)
    return ev


L = listener.Listener("")
listener.L = L; listener.ensure = lambda dsn: L
changes.Reading.look = look
changes._stream_cursor = lambda caller, cur, nodes: json.loads(cur) if cur else {"after": 0}
changes.sealing.SEAL = Seal()
counters.record = lambda call, status, *a: LINES.append((call, status))
server = app.Server(("127.0.0.1", 0), Req); server.daemon_threads = True
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]
NODE = "00000000-0000-4000-8000-%012d"


def ask(i, wait, who="olga"):
    c = socket.create_connection(("127.0.0.1", PORT)); c.settimeout(10)
    c.sendall(("GET /v1/stream?nodes=%s&wait=%s HTTP/1.0\r\nX-Who: %s\r\n\r\n" % (NODE % i, wait, who)).encode()); return c


def answer(c):
    b = b""
    while True:
        part = c.recv(65536)
        if not part: break
        b += part
    c.close(); head, _, body = b.partition(b"\r\n\r\n")
    return int(head.split()[1]), head.decode(), json.loads(body)


def until(fn, s=5.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if fn(): return True
        time.sleep(0.01)
    return False


def write(i, what):
    SEEN.setdefault(NODE % i, []).append(what); L._wake([NODE % i])


def kept(): return len(waiting._ONE[0].kept) if waiting._ONE else 0


before = threading.active_count()
many = [ask(i, 25, "p%d" % i) for i in range(200)]
C.add("two hundred readers wait", until(lambda: kept() == 200), kept())
C.add("they hold no thread: the one that keeps them and the four that read", until(lambda: threading.active_count() <= before + 5), threading.active_count() - before)
C.add("a waiting request counts as one being answered, so a stop does not cut it", len(time_bound.REQS) == 200, len(time_bound.REQS))
t = time.monotonic(); write(7, "seven"); st, head, b = answer(many[7])
C.add("a change reaches its reader within a second", st == 200 and b["events"] == ["seven"] and time.monotonic() - t < 1.0, (st, b, time.monotonic() - t))
C.add("the answer has the headers of any other", all(h in head for h in ("X-Request-Id", "Server-Timing", "Cache-Control: no-store")), head)
C.add("nobody else was answered", kept() == 199, kept())
C.add("a look is made as the reader's own caller", all(a == b for a, b in LOOKS), [x for x in LOOKS if x[0] != x[1]][:3])
t = time.monotonic()
for i in range(8, 200): write(i, i)
got = [answer(many[i]) for i in range(8, 200)]
C.add("a change for all reaches each its own, within two seconds", all(g[2]["events"] == [i] for i, g in zip(range(8, 200), got, strict=True)) and time.monotonic() - t < 2.0, time.monotonic() - t)

t = time.monotonic(); st, _, b = answer(ask(500, 1))
C.add("a wait that ends is answered with no events, on time", st == 200 and b["events"] == [] and 0.9 < time.monotonic() - t < 1.6, (b, time.monotonic() - t))
c = ask(505, 1); until(lambda: NODE % 505 in L.by_node); time.sleep(0.3); L._wake([NODE % 505]); n = len(LINES); answer(c); time.sleep(0.2)
C.add("woken for nothing and then ended, it is answered once", len(LINES) - n == 1, LINES[n:])
SEEN[NODE % 501] = ["there"]
C.add("what is there already is answered at once", answer(ask(501, 20))[2]["events"] == ["there"])
C.add("a request that does not wait is answered at once", answer(ask(502, 0))[2]["events"] == [])

c = ask(503, 20); until(lambda: any(str(k.reading.nodes[0]) == NODE % 503 for k in list(waiting._ONE[0].kept)))
n = len(LOOKS)
for _ in range(50): L._wake([NODE % 503]); time.sleep(0.01)
C.add("a reader woken often is read for at most four times a second", len(LOOKS) - n <= 4, len(LOOKS) - n)
RAISE[0] = True; L._wake([NODE % 503]); st, _, b = answer(c); RAISE[0] = False
C.add("a read that fails is a 500, not a silence", st == 500 and b == {"error": "server error"}, (st, b))

c = ask(504, 20); until(lambda: any(str(k.reading.nodes[0]) == NODE % 504 for k in list(waiting._ONE[0].kept))); c.close()
write(504, "nobody"); time.sleep(0.6)
C.add("a reader that is gone is let go", all(str(k.reading.nodes[0]) != NODE % 504 for k in list(waiting._ONE[0].kept)) and NODE % 504 not in L.by_node)

waiting.SEND_S = 1.0; n = len(LINES); c = socket.socket(); c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096); c.connect(("127.0.0.1", PORT))
c.sendall(("GET /v1/stream?nodes=%s&wait=20 HTTP/1.0\r\nX-Who: slow\r\n\r\n" % (NODE % 506)).encode()); until(lambda: NODE % 506 in L.by_node)
SEEN[NODE % 506] = ["x" * 1000] * 30000; t = time.monotonic(); L._wake([NODE % 506])
while len(LINES) == n and time.monotonic() - t < 10:
    c.recv(4096); time.sleep(0.05)
C.add("a client that takes its answer little by little holds a thread no longer than SEND_S in all", len(LINES) > n and LINES[-1][1] == 0 and time.monotonic() - t < 3, (LINES[n:], time.monotonic() - t))
c.close(); waiting.SEND_S = 20.0

n = kept(); time_bound.LEAVING[0] = True; t = time.monotonic()
last = [answer(many[i]) for i in range(7)]
C.add("a process that stops answers its waits, with their cursors", n == 7 and all(g[0] == 200 and g[2]["events"] == [] and g[2]["cursor"] for g in last) and time.monotonic() - t < 2, (n, time.monotonic() - t))
time_bound.LEAVING[0] = False
C.add("nothing is left behind", until(lambda: not kept() and not L.by_node and not L.every and not time_bound.REQS and not waiting.held.SOCKETS), (kept(), len(L.by_node), len(time_bound.REQS)))
C.add("each request has its one log line", until(lambda: len(LINES) == 207), len(LINES))
C.done("waiting")
