"""The change listener (core/api/records/listener.py, core/sql/29-changes.sql), over HTTP against a stand.
  BRAIN_API=http://127.0.0.1:<api> BRAIN_SIGNER_KEY=results/api-keys/signer.key \
  BRAIN_ADMIN_DSN="host=127.0.0.1 port=<pg> dbname=brain user=spike password=spike" \
  BRAIN_APP_DSN="host=127.0.0.1 port=<pg> dbname=brain user=core_app password=spike" .venv/bin/python core/tests/api/records/test_listen.py
BRAIN_ADMIN_DSN is the stand's superuser: it terminates the listener's connection (application_name "brain-api listener"), which is
how a dropped listener is simulated, and writes one statement of many nodes. BRAIN_APP_DSN is core_app (brain-api's login). Stand only.
Checks: a change wakes a waiting stream within a tick; a change elsewhere does not; a woken caller still sees only what it may see;
core_stream_changes answers node ids only, in the stream's window, "whole" past its limit, nothing for a rolled-back write; the
listener killed again and again while writers write loses no event and repeats none; the process is not ready while its listener
is down and ready again after; a 20,000-fact batch reaches a stream that waits on every node."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.records import keys
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import os, sys, threading, time, uuid
from urllib.parse import urlencode
import psycopg

C = client.Checks()
ADMIN = os.environ["BRAIN_ADMIN_DSN"]; APP = os.environ["BRAIN_APP_DSN"]


def person(name):
    pid = str(uuid.uuid4()); t = client.token(pid)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=t)[0] == 201
    return pid, t


def node(t, name):
    st, b = client.call("POST", "/v1/node", {"body": {"kind": "Note", "name": name}}, tok=t); assert st == 201, b; return b["id"]


def fact(t, n, i):
    st, b = client.call("POST", "/v1/fact", {"node": n, "body": {"kind": "lt", "i": i}, "source": "listen_test"}, tok=t); assert st in (200, 201), b


def poll(t, cur=None, nodes=None, wait=0, lim=1000):
    q = {"wait": wait, "lim": lim}
    if cur: q["cursor"] = cur
    if nodes: q["nodes"] = ",".join(nodes)
    st, b = client.call("GET", "/v1/stream?" + urlencode(q), tok=t); assert st == 200, b
    return b["events"], b["cursor"]


def drain(t, cur, nodes=None):
    out = []
    while True:
        ev, cur = poll(t, cur, nodes)
        out += ev
        if not ev: return out, cur


def kill_listener():
    with psycopg.connect(ADMIN, autocommit=True) as a:
        return a.execute("SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity WHERE application_name = 'brain-api listener'").fetchone()[0]


ana, ta = person("Ana"); ben, tb = person("Ben")
X, Y = node(ta, "x"), node(ta, "y")
_, c0 = poll(ta, nodes=[X])

# 1 · a change on a watched node wakes the wait within a tick (0.25 s)
lat = []
_, cur = poll(ta, nodes=[X])
for i in range(20):
    res = {}
    def wait_once(res=res, cur=cur):
        t0 = time.monotonic(); res["ev"], res["cur"] = poll(ta, cur, [X], wait=10); res["s"] = time.monotonic() - t0
    th = threading.Thread(target=wait_once); th.start(); time.sleep(0.3)
    w0 = time.monotonic(); fact(ta, X, i); th.join(); lat.append(time.monotonic() - w0); cur = res["cur"]
    assert len(res["ev"]) >= 1, res
lat.sort()
C.add("a change wakes a waiting stream within a tick: 20 of 20 delivered, write-to-answer p50 %.0f ms, max %.0f ms" % (lat[10] * 1000, lat[-1] * 1000),
      lat[-1] < 1.0, lat)

# 1b · waiting streams do not ask the database: 50 waits for 6 s; the old loop asked 4 times a second each (1,200 transactions)
with psycopg.connect(ADMIN, autocommit=True) as a:
    xc = lambda: (a.execute("SELECT pg_stat_clear_snapshot()"), a.execute("SELECT xact_commit FROM pg_stat_database WHERE datname = current_database()").fetchone()[0])[1]
    _, c50 = poll(ta, nodes=[Y]); ths = [threading.Thread(target=poll, args=(ta, c50, [Y], 6)) for _ in range(50)]
    [t_.start() for t_ in ths]; time.sleep(1); x0 = xc(); time.sleep(4); x1 = xc(); [t_.join() for t_ in ths]
C.add("50 waiting streams cost %d database transactions in 4 s (polling: ~800; the listener alone: ~16)" % (x1 - x0), x1 - x0 < 100, x1 - x0)

# 2 · a change elsewhere does not end the wait
_, cur = poll(ta, nodes=[X])
t0 = time.monotonic(); th = threading.Thread(target=lambda: (time.sleep(0.5), fact(ta, Y, 0))); th.start()
ev, cur = poll(ta, cur, [X], wait=3); s = time.monotonic() - t0; th.join()
C.add("a change on another node does not end the wait (answered after %.2f s, %d events)" % (s, len(ev)), not ev and s >= 2.9, s)

# 3 · a woken caller still sees only what it may see: Ben waits on Ana's private node; Ana writes on it
_, cb = poll(tb, nodes=[X])
t0 = time.monotonic(); th = threading.Thread(target=lambda: (time.sleep(0.5), fact(ta, X, 99))); th.start()
ev, cb = poll(tb, cb, [X], wait=3); s = time.monotonic() - t0; th.join()
C.add("a caller woken by a node it may not see gets nothing and keeps waiting (after %.2f s, %d events)" % (s, len(ev)), not ev and s >= 2.9, s)

# 4 · core_stream_changes (core_app, no caller): node ids only, the stream's window, "whole" past the limit, nothing rolled back
with psycopg.connect(APP, autocommit=True) as c, psycopg.connect(ADMIN, autocommit=True) as a:
    q = lambda lo, lim: c.execute("SELECT hi::text, nodes::text[], whole FROM core_stream_changes(%s::numeric, %s)", (lo, lim))
    cur4 = q(None, 1); cols = [d.name for d in cur4.description]; lo = cur4.fetchone()[0]
    fact(ta, Y, 1); time.sleep(0.1); hi, ns, whole = q(lo, 1000).fetchone()
    C.add("core_stream_changes answers (hi, nodes, whole) only: the written node, nothing of its body", cols == ["hi", "nodes", "whole"] and ns == [Y] and whole is False, (cols, ns))
    hi2, ns2, _ = q(hi, 1000).fetchone()
    C.add("the next window does not name it again", not ns2, ns2)
    a.execute("BEGIN"); a.execute("SELECT set_config('core.caller', %s, true)", (keys.fid(1),))
    a.execute("""INSERT INTO fact (node, body, source) VALUES (%s, '{"kind": "lt-rolled-back"}', 'listen_test')""", (Y,)); a.execute("ROLLBACK")
    time.sleep(0.1); _, ns3, _ = q(hi2, 1000).fetchone()
    C.add("a rolled-back write is named by no window", not ns3 or Y not in ns3, ns3)
    many = [node(ta, "m%d" % k) for k in range(30)]
    lo = q(None, 1).fetchone()[0]
    a.execute("SELECT set_config('core.caller', %s, false)", (keys.fid(1),))
    a.execute("""INSERT INTO fact (node, body, source) SELECT unnest(%s::uuid[]), '{"kind": "lt-many"}', 'listen_test'""", (many,))
    time.sleep(0.1); _, ns4, whole4 = q(lo, 20).fetchone(); _, ns5, whole5 = q(lo, 1000).fetchone()
    C.add("past its limit it says «whole» (30 nodes in one statement, limit 20); under it, all 30 (%d named)" % len(ns5 or []),
          whole4 is True and whole5 is False and set(ns5 or []) >= set(many), (whole4, whole5))

# 5 · the listener killed again and again while writers write: no event lost, none repeated
NODES = [node(ta, "h%d" % k) for k in range(4)]
_, start = poll(ta, nodes=NODES)
WR, ROUNDS = 8, 100
want = WR * ROUNDS; stop = threading.Event(); seen = [[], []]; kills = [0]

def writer(k):
    for r in range(ROUNDS): fact(ta, NODES[(k + r) % 4], k * 1000 + r)

def reader(j):
    cur = start
    while not stop.is_set():
        ev, cur = poll(ta, cur, NODES, wait=5, lim=50); seen[j] += ev
    ev, cur = drain(ta, cur, NODES); seen[j] += ev

def killer():
    while not stop.is_set():
        time.sleep(0.3); kills[0] += kill_listener()

rs = [threading.Thread(target=reader, args=(j,)) for j in range(2)]; [r.start() for r in rs]
kt = threading.Thread(target=killer); kt.start()
ws = [threading.Thread(target=writer, args=(k,)) for k in range(WR)]; [w.start() for w in ws]; [w.join() for w in ws]
time.sleep(1); stop.set(); kt.join(); [r.join() for r in rs]
for j in range(2):
    ids = [e["id"] for e in seen[j] if e["body"].get("kind") == "lt"]
    C.add("reader %d across %d listener kills: %d of %d facts, %d repeated" % (j + 1, kills[0], len(set(ids)), want, len(ids) - len(set(ids))),
          len(set(ids)) == want and len(ids) == len(set(ids)) and kills[0] >= 3, (len(ids), kills[0]))

# 6 · not ready while the listener is down, ready again after it reconnects
time.sleep(3); n = kill_listener(); codes = []; ok_again = None; t0 = time.monotonic()
while time.monotonic() - t0 < 10:
    st2, _ = client.call("GET", "/readyz"); codes.append(st2)
    if st2 == 200 and 503 in codes: ok_again = time.monotonic() - t0; break
    time.sleep(0.02)
C.add("readyz: 503 while the listener is down (%d dropped; %d probes 503), 200 again after %.2f s" % (n, codes.count(503), ok_again or -1),
      ok_again is not None and n == 1, codes[:20])

# 7 · a wait that started while the listener was down still gets the change. Only the reconnect's wake can deliver it before the
# wait's end: a new session's window starts at its connect, so no tick after it names a change written before it.
_, cur = poll(ta, nodes=[X]); res = {}
def w7(): t0 = time.monotonic(); res["ev"], _ = poll(ta, cur, [X], wait=25); res["s"] = time.monotonic() - t0
time.sleep(3); kill_listener(); th = threading.Thread(target=w7); th.start(); time.sleep(0.05); fact(ta, X, 7); th.join()
C.add("a change written while the listener is down reaches the waiting stream through the reconnect's wake, not the wait's end (after %.2f s of 25)" % res["s"],
      len(res["ev"]) >= 1 and res["s"] < 8, res)

# 8 · the 20,000-fact batch, read by a stream waiting on every node
B = [node(ta, "b%d" % k) for k in range(20)]
_, curall = poll(ta)
got = []
def reader_all():
    global curall
    while len(got) < 20000:
        ev, curall = poll(ta, curall, None, wait=25, lim=1000); got.extend(e for e in ev if e["body"].get("kind") == "lt-batch")
rt = threading.Thread(target=reader_all, daemon=True); rt.start()
ops = [{"op": "fact", "node": B[i % 20], "body": {"kind": "lt-batch", "i": i}, "source": "listen_test"} for i in range(20000)]
t0 = time.monotonic(); st, b = client.call("POST", "/v1/batch", {"ops": ops}, tok=ta); bs = time.monotonic() - t0
rt.join(timeout=60)
C.add("a 20,000-fact batch (%s in %.1f s) reaches a stream waiting on every node (%d of 20000)" % (st, bs, len(got)),
      st == 200 and len(got) == 20000 and len({e["id"] for e in got}) == 20000, (st, str(b)[:200]))
print("BATCH_SECONDS %.2f" % bs)

# the stream itself: no event of this run lost on the first node list (all of X's facts are in order once)
ev, _ = drain(ta, c0, [X]); ids = [e["id"] for e in ev]
C.add("the stream on x from the start: %d events, in order, none repeated" % len(ids), ids == sorted(set(ids)), ids[:5])
C.done("listen_test")
