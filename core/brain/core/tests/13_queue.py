"""The queue's open-item index (core/sql/22-queue-open.sql, schema step 9, A18) and claim's cost against a long history.
1. queue_open equals its rebuild and an independent computation from link and fact (done here, never reading queue_open) after
   seeded random writes, after `in` links racing done on the same item, and after a done fact is removed; planted faults are found
   and repaired; the application role can neither read the table nor run its upkeep.
2. Hostile: a stranger gets "no such queue"; a caller who sees the queue but may not change an item never gets it and cannot
   finish it; no lease theft (a forged, expired or other worker's lease cannot finish an item; a live lease is never taken again);
   a done item is never claimed again; a hand-written done (the known gap of 16) only takes the writer's own item out.
3. Speed, the A18 pass line (spikes/a18-claim-history/PASS.md): claim p50 and p95 on a queue holding 100,000 done items within
   1.5 times the same queue shape with none, at 1 and at 12 workers; no item leased twice while its lease lives. Reported with
   no line: done's cost on both queues, and the stream's listing of a fresh window before and after the history is written."""
import random, statistics, threading, time
import psycopg
from lib import *

DB = "core_queue"; HIST = 100000; OPEN = 8000; LEASE = 60
w = World(DB); su = w.su; C = Checks(); numbers = {}
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
W = w.person(2, "worker"); V = w.person(3, "viewer"); S = w.person(4, "stranger"); W2 = w.person(5, "second worker")
check = lambda: w.one("SELECT core_queue_open_check()")
CLAIM = "SELECT item::text, lease::text, until FROM core_claim(%s, %s)"
DONE = "SELECT core_done(%s, %s, '{}'::jsonb)"

def items(caller, q, n, done=False, body="i"):
    """n new items in queue q, made by caller in batches; done=True also writes a done fact on each (history). -> ids"""
    out = []
    for k in range(0, n, 5000):
        m = min(5000, n - k)
        with As(w.su, caller) as x:   # SETUP: test-chosen ids, as the owner with the caller set (step 12)
            x.execute("SET LOCAL ROLE core_owner")   # S4: only the core's roles write `queue` facts
            ids = x.execute("SELECT array_agg(core_new_id()::text ORDER BY g) FROM generate_series(1, %s) g", (m,)).fetchone()[0]   # a new node is invisible until its change link exists: take the ids first
            x.execute("INSERT INTO node (id, body) SELECT unnest(%s::uuid[]), %s", (ids, body))
            x.execute("INSERT INTO link (src, dst, kind) SELECT unnest(%s::uuid[]), %s, 5", (ids, q))
            if done: x.execute("""INSERT INTO fact (node, body, source) SELECT unnest(%s::uuid[]), '{"op":"done","lease":null,"result":{}}', 'queue'""", (ids,))
        out += ids
    return out
def truth():
    """open items from link and fact alone"""
    done = {r[0] for r in su.execute("SELECT DISTINCT node::text FROM fact WHERE source = 'queue' AND body->>'op' = 'done'").fetchall()}
    return {(d, s) for s, d in su.execute("SELECT src::text, dst::text FROM link WHERE kind = 5").fetchall() if s not in done}
stored = lambda: {(q, i) for q, i in su.execute("SELECT queue::text, item::text FROM queue_open").fetchall()}
def equal(tag):
    t, s = truth(), stored()
    C.add("%s: queue_open equals the independent computation and its rebuild (check 0)" % tag, t == s and check() == 0,
          "missing %d, extra %d, check %d" % (len(t - s), len(s - t), check()))

# ---------- 1. kept exact
Q1 = w.node(W, 100, "queue 1"); Q2 = w.node(W, 101, "queue 2"); Q3 = w.node(W, 102, "queue 3"); QS = [Q1, Q2, Q3]
r = random.Random(7); pool = items(W, Q1, 40)
for step in range(400):
    op = r.random(); x = r.choice(pool); q = r.choice(QS)
    if op < .3: w.act(W, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, q))
    elif op < .45: w.act(W, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5", (x, q))
    elif op < .8:
        got = w.run(W, CLAIM, (q, 30))
        if got and r.random() < .7: w.act(W, DONE, (got[0][0], got[0][1]))
    elif op < .85: w.act(W, """INSERT INTO fact (node, body, source) VALUES (%s, '{"op":"done"}', 'queue')""", (x,))
    else: pool += items(W, q, 1)
equal("after 400 seeded random writes (in added and removed, claims, dones, hand dones, new items)")

# `in` racing done on the same item: neither may miss the other
raced = 0
for k in range(30):
    x = items(W, Q1, 1)[0]
    with As(w.app, W) as c:
        got = c.execute(CLAIM, (Q1, 60)).fetchall()
    while got and got[0][0] != x:                       # finish the older open items first so the claim lands on x
        w.run(W, DONE, (got[0][0], got[0][1])); got = w.run(W, CLAIM, (Q1, 60))
    if not got: continue
    out = w.race([(W, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (x, QS[1 + k % 2])), (W, DONE, (x, got[0][1]))]); raced += 1
equal("after %d races of an `in` link against done on the same item" % raced)
numbers["races"] = raced

# a done fact removed (as erase does for the facts its person wrote): the item is open again in every queue it is in
x = items(W, Q2, 1)[0]; w.link(W, x, Q3, IN); got = w.run(W, CLAIM, (Q2, 60))
while got[0][0] != x: w.run(W, DONE, (got[0][0], got[0][1])); got = w.run(W, CLAIM, (Q2, 60))
w.run(W, DONE, (x, got[0][1])); gone = w.one("SELECT count(*) FROM queue_open WHERE item = %s", (x,))
with su.transaction():
    su.execute("ALTER TABLE fact DISABLE TRIGGER fact_no_change")
    su.execute("DELETE FROM fact WHERE node = %s AND source = 'queue' AND body->>'op' = 'done'", (x,))
    su.execute("ALTER TABLE fact ENABLE TRIGGER fact_no_change")
back = w.one("SELECT count(*) FROM queue_open WHERE item = %s", (x,))
C.add("a done fact removed gives the item back to both its queues", gone == 0 and back == 2, "after done %d rows, after removal %d" % (gone, back))
equal("after a done fact was removed")

# planted faults
a = su.execute("SELECT queue, item FROM queue_open LIMIT 1").fetchone()
su.execute("DELETE FROM queue_open WHERE queue = %s AND item = %s", a)
d = w.rows("SELECT queue, item, what FROM core_queue_open_diff()")
C.add("planted: a deleted row is found and named 'missing'", d == [(a[0], a[1], "missing")], d)
C.add("planted: the repair changes exactly that row", w.one("SELECT core_queue_open_repair()") == 1 and check() == 0)
su.execute("INSERT INTO queue_open VALUES (%s, %s)", (Q3, W))
d = w.rows("SELECT what FROM core_queue_open_diff()")
C.add("planted: an added row is found and named 'extra', and repaired", d == [("extra",)] and w.one("SELECT core_queue_open_repair()") == 1 and check() == 0)
C.add("the repair never empties the table", w.one("SELECT count(*) FROM queue_open") > 0)
for q in ("SELECT * FROM queue_open", "SELECT core_queue_open_check()", "SELECT core_queue_open_repair()", "SELECT * FROM core_queue_open_rebuilt()",
          "DELETE FROM queue_open"):
    C.refused("the application role cannot run «%s»" % q, lambda q=q: w.run(W, q), "permission denied")

# ---------- 2. hostile
Q4 = w.node(W, 103, "queue 4"); its = [x[0] for x in w.rows("SELECT id::text FROM node WHERE id = ANY(%s::uuid[]) ORDER BY seq", (items(W, Q4, 4),))]   # F2: core order
w.link(W, V, Q4, SEE); [w.link(W, V, i, SEE) for i in its]               # V sees the queue and its items, may change none
C.refused("a stranger cannot claim: no such queue", lambda: w.run(S, CLAIM, (Q4, 30)), "no such queue")
C.add("a caller who may not change the items gets nothing", w.run(V, CLAIM, (Q4, 30)) == [])
a = w.run(W, CLAIM, (Q4, 60))[0]
C.add("claim takes the first open item in the core's order (seq, F2)", a[0] == its[0], a)
C.refused("that caller cannot finish an item it may not change", lambda: w.run(V, DONE, (a[0], a[1])), "no such item")
w.link(W, W2, Q4, CHANGE); [w.link(W, W2, i, CHANGE) for i in its]          # a second worker who may change every item
b = w.run(W2, CLAIM, (Q4, 60))[0]
C.add("a live lease is never taken again: the second worker gets the next item", b[0] == its[1], b)
C.refused("lease theft: the second worker cannot finish the first one's item with its own lease", lambda: w.run(W2, DONE, (a[0], b[1])), "not the item's live lease")
C.refused("a forged lease cannot finish an item", lambda: w.run(W, DONE, (a[0], fid(999))), "not the item's live lease")
# step 11 (independent run): the lease id is readable in the item's facts; another holder of change who presents it is refused
C.refused("lease theft with the RIGHT lease id: a second worker with change on the item cannot finish the first one's item", lambda: w.run(W2, DONE, (a[0], a[1])), "not the item's live lease")
w.run(W, DONE, (a[0], a[1]))
C.refused("an item is done exactly once", lambda: w.run(W, DONE, (a[0], a[1])), "already done")
c = w.run(W, CLAIM, (Q4, 1))[0]; time.sleep(1.3)
d2 = w.run(W2, CLAIM, (Q4, 60))[0]
C.add("a lease past its end is no lease: the item is claimed again", c[0] == its[2] and d2[0] == its[2], (c, d2))
C.refused("the expired lease cannot finish it", lambda: w.run(W, DONE, (c[0], c[1])), "not the item's live lease")
w.run(W2, DONE, (d2[0], d2[1])); w.run(W2, DONE, (b[0], b[1]))
e = w.run(W, CLAIM, (Q4, 60))
C.add("done items are never claimed again: only the last one is left", [x[0] for x in e] == [its[3]], e)
mine = items(W2, Q4, 1)[0]
C.refused("a hand-written done on another's item is refused", lambda: w.run(V, """INSERT INTO fact (node, body, source) VALUES (%s, '{"op":"done"}', 'queue')""", (its[3],)), "")
C.refused("a hand-written done on the writer's own item is refused since step 15 (D1: queue facts are the core's)", lambda: w.run(W2, """INSERT INTO fact (node, body, source) VALUES (%s, '{"op":"done"}', 'queue')""", (mine,)), "written by the core only")
C.add("...and the item stays open", w.one("SELECT count(*) FROM queue_open WHERE item = %s", (mine,)) == 1)
equal("after the hostile cases")

# ---------- 3. speed
def stream_listing(tag):
    """the stream's listing of a fresh window of 100 facts, as the worker: p50 of 30 reads (ms)"""
    h0, t0 = w.run(W, "SELECT h, t FROM core_stream_mark()")[0]
    x = items(W, Q3, 1)[0]
    for k in range(100): w.run(W, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'test')", (x, '{"k":%d}' % k))
    h1 = w.run(W, "SELECT h FROM core_stream_mark()")[0][0]; c = w.session(W); ts = []; n = 0
    for k in range(30):
        t = time.perf_counter(); n = len(c.execute("SELECT id FROM core_stream(%s, %s, %s, 0, NULL, 200)", (h0, h1, t0)).fetchall()); ts.append((time.perf_counter() - t) * 1000)
    c.close(); numbers["stream_" + tag] = dict(p50_ms=round(statistics.median(ts), 3), rows=n)
    return n
n0 = stream_listing("before_history")

QA = w.node(W, 200, "queue with history"); QB = w.node(W, 201, "queue without history")
t = time.time(); items(W, QA, HIST, done=True, body="h"); numbers["history_write_s"] = round(time.time() - t, 1)
items(W, QA, OPEN); items(W, QB, OPEN); su.execute("ANALYZE")
n1 = stream_listing("after_history")
C.add("the stream lists the whole fresh window before and after the history", n0 >= 101 and n1 >= 101, (n0, n1))
numbers["queue_a"] = dict(in_links=w.one("SELECT count(*) FROM link WHERE dst = %s AND kind = 5", (QA,)), open=w.one("SELECT count(*) FROM queue_open WHERE queue = %s", (QA,)))

def bench(q, workers, per):
    """workers threads, each its own session as W, per claim+done pairs. -> (claim ms list, done ms list)"""
    cl, dn = [], []; lock = threading.Lock(); bar = threading.Barrier(workers)
    def f():
        c = w.session(W); a, b = [], []; bar.wait()
        for k in range(per):
            t = time.perf_counter(); r = c.execute(CLAIM, (q, LEASE)).fetchone(); a.append((time.perf_counter() - t) * 1000)
            if r is None: break
            t = time.perf_counter(); c.execute(DONE, (r[0], r[1])); b.append((time.perf_counter() - t) * 1000)
        c.close()
        with lock: cl.extend(a); dn.extend(b)
    ts = [threading.Thread(target=f) for _ in range(workers)]; [x.start() for x in ts]; [x.join() for x in ts]
    return cl, dn
bench(QA, 1, 100); bench(QB, 1, 100)                     # warm-up, not counted
res = {}
for rd in range(2):                                      # alternate the two queues so drift hits both alike
    for workers, per in ((1, 800), (12, 100)):
        for name, q in (("empty", QB), ("history", QA)):
            cl, dn = bench(q, workers, per); k = (workers, name)
            res.setdefault(k, ([], [])); res[k][0].extend(cl); res[k][1].extend(dn)
q = lambda xs, p: round(sorted(xs)[min(len(xs) - 1, int(len(xs) * p))], 3)
for workers in (1, 12):
    e, h = res[(workers, "empty")], res[(workers, "history")]
    row = dict(claims=[len(e[0]), len(h[0])], claim_p50_ms=[q(e[0], .5), q(h[0], .5)], claim_p95_ms=[q(e[0], .95), q(h[0], .95)],
               done_p50_ms=[q(e[1], .5), q(h[1], .5)], done_p95_ms=[q(e[1], .95), q(h[1], .95)])
    row["ratio_p50"] = round(row["claim_p50_ms"][1] / row["claim_p50_ms"][0], 2); row["ratio_p95"] = round(row["claim_p95_ms"][1] / row["claim_p95_ms"][0], 2)
    numbers["workers_%d" % workers] = row
    C.add("A18 line, %d worker(s): claim p50 and p95 with %d done items within 1.5x of none" % (workers, HIST),
          row["ratio_p50"] <= 1.5 and row["ratio_p95"] <= 1.5 and min(row["claims"]) >= 1000, row)
twice = w.one("""SELECT count(*) FROM (SELECT f.node FROM fact f JOIN link k ON k.src = f.node AND k.kind = 5 AND k.dst IN (%s, %s)
                 WHERE f.source = 'queue' AND f.body->>'op' = 'lease' GROUP BY f.node HAVING count(*) > 1) x""", (QA, QB))
dones = w.one("""SELECT count(*) FROM (SELECT f.node FROM fact f JOIN link k ON k.src = f.node AND k.kind = 5 AND k.dst = %s
                 WHERE f.source = 'queue' AND f.body->>'op' = 'done' GROUP BY f.node HAVING count(*) > 1) x""", (QB,))
C.add("no item leased twice while its lease lives (60 s leases, every timed item), none done twice", twice == 0 and dones == 0, "leased twice %d, done twice %d" % (twice, dones))
equal("after the timed runs")

h = numbers["workers_12"]
finish("13_queue", C, "claim with %d done items vs none: p50 %.2fx/%.2fx, p95 %.2fx/%.2fx at 1/12 workers; queue_open exact" % (
    HIST, numbers["workers_1"]["ratio_p50"], h["ratio_p50"], numbers["workers_1"]["ratio_p95"], h["ratio_p95"]), numbers,
    "stand container (STAND_LIMITS); one identity for all workers; %d s leases" % LEASE)
