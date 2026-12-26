"""C3b's checks 5-13: one order for the brain-wide locks, a named 503 for each wait, one bound from a request's arrival (core/sql/50-locks.sql,
core/api/records/kinds.py write_locks, Slot, db_fail), against a stand at the slice's tip whose brain-api runs BRAIN_TX_MAX_S=<bound> (TX_MAX_S here,
the same) and its default pool of 16:
  BRAIN_API=.. BRAIN_SIGNER_KEY=.. BRAIN_DSN=<core_app on that stand> PSQL="<psql as that stand's superuser, -qtA>" TX_MAX_S=30 \
  .venv/bin/python <this file>
Outside sessions go through PSQL. The pool-of-one case runs the server's own Slot in this process, on BRAIN_DSN. Each refuses to start without
its setting (no default). The feed half of check 12 runs the feed door's own function in this process too, on that bound, its upstream stood in."""

import os
import sys

BRAIN = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."))
sys.path.insert(0, BRAIN)

from core.api.connections import broker
from core.api.connections import feed
from core.api.connections import reader
from core.api.records import batch as records_batch
from core.api.records import listener
from core.api.records import nodes
from core.api.request import caller_tokens
from core.api.request import context
from core.api.request import errors
from core.api.request import postgres
from core.api.request import time_bound
from core.api.request import transaction
from core.api.server import ready
from core.api.server import routes
from core.tests import client
from core.tests.api import stand_in   # noqa: F401  hands each folder what it asks of the ones above
import io, json, os, subprocess, sys, time, urllib.error, urllib.parse, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor

C = client.Checks()
PSQL = (os.environ.get("PSQL") or sys.exit("set PSQL to your own stand (no default)")).split()
DSN = os.environ.get("BRAIN_DSN") or sys.exit("set BRAIN_DSN to your own stand's core_app (no default)")
B = float(os.environ.get("TX_MAX_S", "30"))
EX = ThreadPoolExecutor(48)


def who(name):
    pid = str(uuid.uuid4()); b = caller_tokens.issue(client.key(), pid, 7200)
    assert client.call("POST", "/v1/node", {"id": pid, "body": {"kind": "Person", "name": name}}, tok=b)[0] == 201
    return pid, b


def made(b, kind):
    st, r = client.call("POST", "/v1/node", {"body": {"kind": kind}}, tok=b); assert st == 201, r
    return r["id"]


def rev(b, nid): return client.call("GET", "/v1/node/" + nid, tok=b)[1]["rev"]


def waited(method, path, b, body=None):
    """-> (status, answer), with room past the bound (client.call gives up at 30 s, the default bound itself, before a 503 bound arrives)"""
    h = {"Authorization": "Bearer " + b, "Content-Type": "application/json"}
    q = urllib.request.Request(client.API + path, None if body is None else json.dumps(body).encode(), h, method=method)
    try:
        with urllib.request.urlopen(q, timeout=B + 15) as r: st, raw = r.status, r.read()
    except urllib.error.HTTPError as e: st, raw = e.code, e.read()
    try: return st, json.loads(raw or b"null")
    except ValueError: return st, raw.decode(errors="replace")


def batch(b, ops):
    """-> (status, reason, seconds, answer)"""
    t0 = time.monotonic(); st, r = waited("POST", "/v1/batch", b, {"ops": ops})
    return st, (r.get("reason") if isinstance(r, dict) else None), time.monotonic() - t0, r


def filed(coll, ref="$n"):
    """a new Item filed in coll"""
    return [{"op": "node", "as": ref, "body": {"kind": "Item"}}, {"op": "link", "src": ref, "dst": coll, "kind": "in"}]


def edit(nid, r, n): return {"op": "edit", "id": nid, "rev": r, "set": {"n": n}}


def outside(q):
    """an outside session (PSQL) running q, left to run: -> its process"""
    p = subprocess.Popen(PSQL, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True)
    p.stdin.write(q + "\n"); p.stdin.close(); return p


def sql(q): return subprocess.run(PSQL, input=q + "\n", capture_output=True, text=True).stdout.strip()


def locked(nid, secs): return outside("BEGIN; SELECT 1 FROM node WHERE id = '%s' FOR UPDATE; SELECT pg_sleep(%s); ROLLBACK;" % (nid, secs))


A, ta = who("locks A"); G = made(ta, "Group"); K = made(ta, "Collection")
ppl = [made(ta, "Person") for _ in range(102)]
def mem(p): return {"op": "link", "src": p, "dst": G, "kind": "member"}

# 5 · concurrency § 2 C: [node + in, member] against [member, node + in], 50 rounds
res = []
for i in range(50):
    f1, f2 = EX.submit(batch, ta, filed(K) + [mem(ppl[2 * i])]), EX.submit(batch, ta, [mem(ppl[2 * i + 1])] + filed(K))
    res += [f1.result(), f2.result()]
n = client.call("GET", "/v1/count?node=%s&kind=member&dir=in" % G, tok=ta)[1].get("count")
C.add("5 · § 2 C, 50 rounds of [node + in, member] against [member, node + in]: no 503 deadlock", not [r for r in res if r[1] == "deadlock"],
      [r[:2] for r in res if r[0] != 200][:5])
C.add("5 · each batch is applied whole or not at all (members = the batches that answered 200, and some did)", n == sum(1 for r in res if r[0] == 200) and n > 0, n)

# 6 · § 2 D: [edit X, node + in] against [node + in, edit X], 50 rounds
X = made(ta, "Item"); res = []
for i in range(50):
    e = edit(X, rev(ta, X), i)
    f1, f2 = EX.submit(batch, ta, [e] + filed(K)), EX.submit(batch, ta, filed(K) + [e])
    res += [f1.result(), f2.result()]
C.add("6 · § 2 D, 50 rounds of [edit X, node + in] against [node + in, edit X]: no 503 deadlock; the later one 409 stale or 200",
      all(r[0] in (200, 409) for r in res), [r[:2] for r in res if r[0] not in (200, 409)][:5])


# 7 · § 6 D: 16 writers, each creating a node and filing it in its own collection for 8 s
def writer(b, coll, secs):
    n, bad, end = 0, [], time.monotonic() + secs
    while time.monotonic() < end:
        st, why, _, _ = batch(b, filed(coll))
        if st == 200: n += 1
        else: bad.append((st, why))
    return n, bad


W = [who("locks w%d" % i) for i in range(16)]; WK = [made(b, "Collection") for _, b in W]
one = writer(W[0][1], WK[0], 8)
many = [f.result() for f in [EX.submit(writer, b, k, 8) for (_, b), k in zip(W, WK, strict=False)]]
C.add("7 · § 6 D, 16 writers filing for 8 s: no 503 deadlock (per second: one writer %.1f, 16 writers %.1f)" % (one[0] / 8, sum(x[0] for x in many) / 8),
      not [w for x in many + [one] for w in x[1] if w[1] == "deadlock"], [x[1][:3] for x in many if x[1]][:3])

# 8 · § 8: a 200-node import batch, and 4 single filers 150 ms later
fi = EX.submit(batch, ta, [o for i in range(200) for o in filed(K, "$i%d" % i)]); time.sleep(0.15)
fs = [EX.submit(batch, b, filed(k)) for (_, b), k in zip(W[:4], WK[:4], strict=False)]
got = [fi.result()] + [f.result() for f in fs]
C.add("8 · § 8 C2, a 200-node import and 4 single filers 150 ms later: no 503 deadlock; the filers wait for the import, then 200",
      all(r[0] == 200 for r in got), [r[:3] for r in got])

# 9 · § 8 B: a node lock kept 45 s from outside, 20 edits of that node, pool 16
Y = made(ta, "Item"); lk = locked(Y, 45); time.sleep(1); ry = rev(ta, Y)


def look(nid):
    t0 = time.monotonic(); st, r = waited("GET", "/v1/node/" + nid, ta)
    return st, (r.get("reason") if isinstance(r, dict) else None), time.monotonic() - t0


eds = [EX.submit(batch, ta, [edit(Y, ry, i)]) for i in range(20)]; rd = EX.submit(look, K)
got, r = [f.result() for f in eds], rd.result()
C.add("9 · § 8 B, every edit answers within the bound of its arrival: 503 lock_wait, busy or bound (its slot came late), none waits 45 s",
      all(st == 503 and why in ("lock_wait", "busy", "bound") and s <= B + 1 for st, why, s, _ in got), [(st, why, round(s, 1)) for st, why, s, _ in got])
C.add("9 · an unrelated read answers within the bound too, 200 or 503 busy", (r[0] == 200 or r[1] == "busy") and r[2] <= B + 1, r)
lk.kill()

# 10 · each reason
X1, Y1 = made(ta, "Item"), made(ta, "Item"); r1 = {x: rev(ta, x) for x in (X1, Y1)}
lk = outside("BEGIN; SET LOCAL deadlock_timeout = '20s'; SELECT 1 FROM node WHERE id = '%s' FOR UPDATE; SELECT pg_sleep(1); "
             "SELECT 1 FROM node WHERE id = '%s' FOR UPDATE; ROLLBACK;" % (Y1, X1))
time.sleep(0.5); st, why, _, ans = batch(ta, [edit(X1, r1[X1], 1), edit(Y1, r1[Y1], 1)]); lk.wait(30)
C.add("10 · deadlock: a forced cycle with an outside session (it waits 20 s before it looks for one) answers 503 deadlock", st == 503 and why == "deadlock", ans)
X2 = made(ta, "Item"); r2 = rev(ta, X2); lk = locked(X2, B + 5); time.sleep(1)
st, why, s, ans = batch(ta, [edit(X2, r2, 1)]); lk.kill()
C.add("10 · lock_wait: a write that waits on an outside lock from its start answers 503 lock_wait before the bound", st == 503 and why == "lock_wait" and s < B,
      (st, why, round(s, 1)))
X3, Y3 = made(ta, "Item"), made(ta, "Item"); r3 = {x: rev(ta, x) for x in (X3, Y3)}
l1, l2 = locked(Y3, 2), locked(X3, B + 5); time.sleep(0.5)
st, why, s, ans = batch(ta, [edit(Y3, r3[Y3], 1), edit(X3, r3[X3], 1)]); l2.kill()
C.add("10 · bound: a wait that starts 1.5 s in runs past the bound from arrival and answers 503 bound", st == 503 and why == "bound" and s <= B + 1,
      (st, why, round(s, 1)))
os.environ["BRAIN_TX_MAX_S"] = "3"                              # this process's own server.py: a bound of 3 s
from psycopg_pool import ConnectionPool
postgres.pool = ConnectionPool(DSN, min_size=0, max_size=1, open=True)
kept = postgres.pool.getconn()                                    # the one slot, kept open from outside any request


def inside(f, *a):
    """f as a request runs it (route() sets the arrival): -> None, or (status, reason, seconds) of its refusal"""
    context.AGENT.t0 = t0 = time.monotonic()
    try: f(*a); return None
    except errors.Fail as e: return e.status, e.extra.get("reason"), round(time.monotonic() - t0, 1)


w = EX.submit(inside, records_batch.write, A, [{"op": "fact", "node": K, "body": {"n": 1}, "source": "locks"}]).result()
g = EX.submit(inside, nodes.get_node, A, K).result()
postgres.pool.putconn(kept)
C.add("10 · busy: pool 1 with its slot kept outside the request: a write and a read each answer 503 busy by the bound, never 500",
      bool(w and g) and w[:2] == g[:2] == (503, "busy") and w[2] <= 3.5 and g[2] <= 3.5, (w, g))

# 11 · /readyz shows the pool and busy_s, and its status stays the listener's
for _ in range(50):
    st, body = ready.readyz()
    if st == 200: break
    time.sleep(0.1)
C.add("11 · after that busy refusal /readyz shows pool {size, free, max} and busy_s, and stays 200 while the listener answers",
      st == 200 and set(body.get("pool") or {}) == {"size", "free", "max"} and isinstance(body.get("busy_s"), (int, float)), (st, body))
for _ in range(60):                               # the stand's own listener may still be reconnecting after an earlier run: up to 30 s
    st, body = client.call("GET", "/readyz")
    if st == 200: break
    time.sleep(0.5)
C.add("11 · the stand's /readyz shows pool and busy_s too", st == 200 and "pool" in body and "busy_s" in body, (st, body))

# 12 · a stream with wait 25 answers after its wait; a feed's open answer outlives the bound
t0 = time.monotonic(); st, r = client.call("GET", "/v1/stream?wait=25&lim=10&nodes=" + X, tok=ta)
C.add("12 · a stream with wait 25 still answers after its wait", st == 200 and time.monotonic() - t0 >= 24, (st, round(time.monotonic() - t0, 1)))
import collections, importlib, threading
FEED = next(getattr(importlib.import_module("core.api." + c.rpartition(".")[0]), c.rpartition(".")[2]) for r in routes.ROUTES for c in r.code if c.startswith("connections.feed."))   # as its route pins it


class Quiet:
    """the upstream stood in: an open answer with no line until closed"""
    def __init__(s): s.ev = threading.Event()
    def __iter__(s): s.ev.wait(); return iter(())
    def close(s): s.ev.set()


class Answer:
    """the request's own answer, as FEED writes it"""
    def __init__(s): s.sent, s.wfile = [], io.BytesIO()
    def send_response(s, st): s.sent.append(st)
    def send_header(s, k, v): pass
    def end_headers(s): pass
    def send(s, st, r): s.sent.append(st)


def open_answer(keep):
    """FEED as a request runs it (this process's bound of 3 s), its upstream quiet for 7 s, its right checked again every 1 s through
    server.tx: -> (the seconds after arrival of each recheck past the bound, its refusal or None)"""
    up, seen = Quiet(), []
    def owner_now(me, tid, d, want_body=False):
        with transaction.tx(me) as c: c.execute("SELECT 1")
        seen.append(time.monotonic() - t0); return me, None, {}
    broker.door_stream = lambda *a, **k: (200, up); reader.node_owner = owner_now; feed.FEED_RECHECK_S = 1.0
    time_bound.long_lived = real if keep else (lambda: None)
    threading.Timer(7, up.close).start()
    d = collections.defaultdict(lambda: None, connection="locks-%s" % keep, reader_calls={})   # the door's other settings: none
    context.AGENT.t0 = t0 = time.monotonic()
    try: FEED(Answer(), A, A, K, d, "lines", {}, None); return [x for x in seen if x > 3], None
    except errors.Fail as e: return [x for x in seen if x > 3], (e.status, e.extra.get("reason"))


real = time_bound.long_lived
ok, oe = EX.submit(open_answer, True).result()
no, ne = EX.submit(open_answer, False).result(); time_bound.long_lived = real
C.add("12 · a feed's open answer outlives the bound: its rechecks past the bound run, none refused (server.py's bound of 3 s in this process)",
      oe is None and len(ok) >= 3, (len(ok), oe))
C.add("12 · the control: without long_lived its first recheck past the bound answers 503 bound into the open answer", ne == (503, "bound") and not no, (no, ne))

# 13 · a batch ending a member link, and a create in a group's key space, take 7005 first (seen from pg_locks at a barrier)
Q = ("SELECT (SELECT count(*) FROM pg_locks b WHERE b.pid = a.pid AND b.locktype = 'advisory' AND b.granted AND b.classid <> 0) "
     "FROM pg_locks a WHERE a.locktype = 'advisory' AND a.classid = 0 AND a.objid = 7005 AND NOT a.granted")
assert batch(ta, [mem(ppl[100]), mem(A)])[0] == 200                  # A a member of G: a key-space create needs it
for name, ops in (("a batch ending a member link", [{"op": "unlink", "src": ppl[100], "dst": G, "kind": "member"}]),
                  ("a create in a group's key space", [{"op": "node", "space": G, "key": "locks-" + uuid.uuid4().hex[:8], "body": {"kind": "Item"}}])):
    lk = outside("BEGIN; SELECT pg_advisory_xact_lock(7005); SELECT pg_sleep(2.5); ROLLBACK;"); time.sleep(0.5)   # pool-leader C: under KIND_LOCK_MS (3 s)
    f = EX.submit(batch, ta, ops); time.sleep(1.5); q = sql(Q); st = f.result()[0]; lk.wait(10)
    C.add("13 · %s waits at 7005 before any node or search bucket lock, then 200" % name, q == "0" and st == 200, (q, st))
# 14 · pool-leader C: a brain-wide lock kept past KIND_LOCK_MS (3 s): the write answers 503 lock_wait after ~3 s, not at the bound
lk = outside("BEGIN; SELECT pg_advisory_xact_lock(7001); SELECT pg_sleep(%s); ROLLBACK;" % (B + 5)); time.sleep(0.5)
st, why, s, ans = batch(ta, [mem(ppl[101])]); lk.kill()
sql("SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' AND classid = 0 AND objid = 7001 AND granted")
C.add("14 · pool-leader C: a member write behind an outside session with 7001 answers 503 lock_wait in about 3 s (KIND_LOCK_MS), not at the bound",
      st == 503 and why == "lock_wait" and 2.5 <= s < 6, (st, why, round(s, 1), ans))
st, why, s, ans = batch(ta, [mem(ppl[101])])
C.add("14 · and with that session gone the same write answers 200 (the request's own lock bound came back after the kind locks)", st == 200, (st, why))

# 15 · pool-leader E: /readyz names whether this process leads (has the worker lock)
with urllib.request.urlopen(client.API + "/readyz", timeout=10) as r: rz = json.loads(r.read())
C.add("15 · pool-leader E: /readyz carries leader true|false", isinstance(rz.get("leader"), bool), rz)
# 16 · the last look may have run beside the checks above, which load the process: wait for one after check 15's answer (one every LOOK_S)
seen = rz.get("tool_lookup"); end = time.monotonic() + listener.LOOK_S + 15
while rz.get("tool_lookup") == seen and time.monotonic() < end:
    time.sleep(1)
    with urllib.request.urlopen(client.API + "/readyz", timeout=10) as r: rz = json.loads(r.read())
look = rz.get("tool_lookup")
C.add("16 · /readyz shows how the next look-up of the tools packages declare went", isinstance(look, dict) and look != seen
      and look["failed"] is None and look["ms"] < 1000, (seen, look))
C.done("locks")
