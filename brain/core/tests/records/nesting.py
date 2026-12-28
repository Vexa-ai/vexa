"""closure: always equal to what the links say, with path counts, for both kinds; no write can skip it.
Covers a churn fixture, concurrent writers, refusals, a group of 20,000, a chain, and both kinds mixed, with uuid ids, rules,
record and walls all on. Compared two ways: core_closure_check() (the one-step check, with counts, which does not grow with
parallel routes) and an independent walk in this file that computes every path count from the links alone."""
import os, random, re, time, threading
import psycopg
from lib import *

w = World("core_closure"); su = w.su; C = Checks()
T = w.person(1); w.mk(T, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
N = 2000
ids = {n: fid(n) for n in range(2, N + 2)}                    # the deterministic id map: churn's node n -> fid(n)
w.mk(T, "INSERT INTO node (id, body) SELECT x, 'n' FROM unnest(%s::uuid[]) x", (list(ids.values()),))
app = w.session(T)                                            # T created every node, so T may change both ends of any link
diff = lambda: w.one("SELECT core_closure_check()")
same = lambda: closure_truth(su) == closure_stored(su)
ADD = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
DEL = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"

# --- 1. the churn fixture: 10,000 seeded member adds and removes, each with the outcome it must have
path = os.path.join(os.environ["RESULTS"], "check-churn.tsv")
fixture("churn", path, "seed=20261120", "nodes=2000", "ops=10000")
lat_add, lat_del, cycles, diffs, wrong, ops, edges = [], [], 0, [], 0, 0, 0
for line in open(path):
    op, s, d, expect = line.split(); s, d = ids[int(s)], ids[int(d)]
    t = time.perf_counter()
    if op == "del":
        n = app.execute(DEL, (s, d, MEMBER)).rowcount; lat_del.append(time.perf_counter() - t); wrong += n != 1; edges -= 1
    else:
        try:
            app.execute(ADD, (s, d, MEMBER)); lat_add.append(time.perf_counter() - t); wrong += expect != "ok"; edges += 1
        except psycopg.errors.CheckViolation:
            cycles += 1; wrong += expect != "cycle"
    ops += 1
    if ops % 1000 == 0: diffs.append(diff())
C.add("churn: the database's answer (accepted or cycle) equals the fixture's independent answer on all %d operations" % ops, wrong == 0, "%d disagreements" % wrong)
rows = su.execute("SELECT count(*), max(paths) FROM closure").fetchone()
C.add("churn: closure has 0 differences at every 1,000 operations (10 comparisons, with path counts)", sum(diffs) == 0 and len(diffs) == 10,
      "differences per check %s; %d links, %d closure rows, max paths %s, %d cycle attempts refused" % (diffs, edges, rows[0], rows[1], cycles))
C.add("churn: ends at the fixture's recorded state (1,817 links, 10,546 closure rows, 7 cycle attempts)", (edges, rows[0], cycles) == (1817, 10546, 7), (edges, rows[0], cycles))
C.add("churn: closure equals the independent walk, every path count", same())
app.execute("DELETE FROM link WHERE kind = 1")
C.add("all member links removed: closure empty", w.one("SELECT count(*) FROM closure") == 0)

# --- 2. both kinds mixed: 10,000 random adds and removes over 1,000 nodes; this file decides "cycle" with its own walk
rnd = random.Random(20261120); M = [ids[n] for n in range(2, 1002)]
live, out, cyc, diffs, wrong, ops = set(), {1: {}, 5: {}}, {1: 0, 5: 0}, [], 0, 0
def reaches(k, frm, to):
    seen, stack = set(), [frm]
    while stack:
        x = stack.pop()
        if x == to: return True
        if x in seen: continue
        seen.add(x); stack.extend(out[k].get(x, ()))
    return False
lat2 = {1: [], 5: []}
while ops < 10000:
    if live and (len(live) > 2400 or rnd.random() < 0.4):
        e = rnd.choice(sorted(live)); app.execute(DEL, e); live.discard(e); out[e[2]][e[0]].discard(e[1]); ops += 1
    else:
        k = rnd.choice((MEMBER, IN)); P_ = M[:len(M) // 2] if k == MEMBER else M[len(M) // 2:]   # groups and filed nodes kept apart
        s, d = rnd.choice(P_), rnd.choice(P_)
        if (s, d, k) in live: continue
        expect_cycle = s == d or reaches(k, d, s)
        t = time.perf_counter()
        try:
            app.execute(ADD, (s, d, k)); lat2[k].append(time.perf_counter() - t); live.add((s, d, k)); out[k].setdefault(s, set()).add(d); wrong += expect_cycle
        except psycopg.errors.CheckViolation:
            cyc[k] += 1; wrong += not expect_cycle
        ops += 1
    if ops % 1000 == 0: diffs.append(diff())
truth = closure_truth(su)
C.add("two kinds: accepted or cycle equals this file's own walk on all 10,000 operations", wrong == 0, "%d disagreements" % wrong)
C.add("two kinds: 0 differences at every 1,000 operations (10 comparisons)", sum(diffs) == 0 and len(diffs) == 10,
      "differences %s; links by kind %s; cycle attempts refused by kind %s" % (diffs, {k: sum(1 for e in live if e[2] == k) for k in (1, 5)}, cyc))
C.add("two kinds: closure equals the independent walk, each kind from its own links only", truth == closure_stored(su), "%d rows" % len(truth))
C.add("two kinds: cycle attempts were exercised for each kind", cyc[1] > 0 and cyc[5] > 0, cyc)
mixed = sum(1 for (k, n, a) in truth if k == 1 and (5, a, n) in truth)
C.add("two kinds: no loop mixes the kinds (a group is never filed in a collection)", mixed == 0, "%d such pairs" % mixed)
try:
    while app.execute("DELETE FROM link WHERE (src, kind, dst) IN (SELECT src, kind, dst FROM link WHERE kind IN (1, 5) LIMIT 100)").rowcount:   # in pieces, by the link's key: link is partitioned by kind, and a ctid names a row only within its partition
        pass
except psycopg.Error as e:   # the refusal's own reason, so a red names it: the link, what T may do on its ends, and the decision's own words
    m = re.search(r"\(([0-9a-f-]{36}) -1-> ([0-9a-f-]{36})\)", e.diag.message_primary or "")
    why = None
    n_ = re.search(r"node ([0-9a-f-]{36})", e.diag.message_primary or "")
    if n_ and not m:
        x = n_.group(1)
        why = dict(change_links=w.rows("SELECT src::text, by::text, until FROM link WHERE dst = %s AND kind = 3", (x,)),
                   creators=w.rows("SELECT holder::text FROM core_creator WHERE node = %s", (x,)), t=str(T))
    if m:
        a, b = m.group(1), m.group(2)
        why = dict(link_there=w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (a, b)),
                   t_sees=w.run(T, "SELECT core_may_see(%s), core_may_see(%s), core_may_change(%s), core_may_change(%s)", (a, b, a, b))[0],
                   creators=w.rows("SELECT node::text, holder::text FROM core_creator WHERE node = ANY(%s::uuid[])", ([a, b],)),
                   change_links=w.one("SELECT count(*) FROM link WHERE dst = ANY(%s::uuid[]) AND kind = 3", ([a, b],)),
                   operator_group=w.one("SELECT core_operator_group()::text"),
                   under_operator_group=w.one("SELECT count(*) FROM closure WHERE node = %s AND kind = 1 AND anc = core_operator_group()", (b,)))
    raise SystemExit("refused removing both kinds: %s / DETAIL: %s / CONTEXT: %s / %s" % (e.diag.message_primary, e.diag.message_detail, e.diag.context, why))
C.add("both kinds removed: closure empty", w.one("SELECT count(*) FROM closure") == 0)

# --- 3. 8 concurrent writers, 2,000 operations each, both kinds, on 400 nodes so that they collide
other = {"n": 0, "again": 0}
def again(c, sql, e, ends):   # 40001 is the closure's «start again»: begun again alone, as the API does (api/records/kinds.py write_locks, records/batch.py)
    try: return c.execute(sql, e)
    except psycopg.errors.SerializationFailure: other["again"] += 1
    with c.transaction():
        c.execute("SELECT core_write_locks(%s::jsonb, true)", (json.dumps([{"src": e[0], "dst": e[1], "kind": e[2], "ends": ends}]),))
        return c.execute(sql, e)
def writer(seed):
    c = w.session(T); r = random.Random(seed); mine = set()
    for _ in range(2000):
        if mine and r.random() < 0.45:
            again(c, DEL, mine.pop(), True)
        else:
            k_ = r.choice((MEMBER, IN)); o_ = 0 if k_ == MEMBER else 200   # groups and filed nodes kept apart
            e = (M[o_ + r.randrange(200)], M[o_ + r.randrange(200)], k_)
            try: again(c, ADD, e, False); mine.add(e)
            except (psycopg.errors.CheckViolation, psycopg.errors.UniqueViolation): pass
            except psycopg.Error as x: other["n"] += 1; print("writer error", repr(x)[:200], flush=True)
    c.close()
t0 = time.perf_counter()
ts = [threading.Thread(target=writer, args=(100 + i,)) for i in range(8)]
[t.start() for t in ts]; [t.join() for t in ts]
conc_s = time.perf_counter() - t0
d3 = diff(); ok3 = same()
C.add("8 concurrent writers x 2,000 operations, both kinds: 0 differences, closure equals the independent walk, no other error (no deadlock)",
      d3 == 0 and ok3 and other["n"] == 0, "differences %d, other errors %d, %d started again, %d links, %d closure rows, %.0f operations a second" %
      (d3, other["n"], other["again"], w.one("SELECT count(*) FROM link WHERE kind IN (1, 5)"), w.one("SELECT count(*) FROM closure"), 16000 / conc_s))
while app.execute("DELETE FROM link WHERE (src, kind, dst) IN (SELECT src, kind, dst FROM link WHERE kind IN (1, 5) LIMIT 100)").rowcount:   # in pieces, by the link's key: link is partitioned by kind, and a ctid names a row only within its partition
    pass

# --- 4. the database maintains it: no way round for the application role
a, b, c3, d4 = M[10], M[11], M[12], M[13]
for name, sql, expect in [
    ("INSERT into closure", "INSERT INTO closure VALUES ('%s', 1, '%s', 1)" % (a, b), "permission denied"),
    ("DELETE from closure", "DELETE FROM closure", "permission denied"),
    ("UPDATE closure", "UPDATE closure SET paths = 9", "permission denied"),
    ("TRUNCATE link", "TRUNCATE link", "permission denied"),
    ("disable triggers", "ALTER TABLE link DISABLE TRIGGER ALL", "must be owner"),
    ("switch triggers off for its session", "SET session_replication_role = replica", "permission denied"),
    ("change the depth setting", "UPDATE core_setting SET val = 1", "permission denied"),
    ("call the repair", "SELECT core_closure_rebuild()", "permission denied"),
    ("call the check", "SELECT core_closure_check()", "permission denied"),
    ("write a member link into the member partition directly", "INSERT INTO link_member (src, dst, kind) VALUES ('%s', '%s', 1)" % (a, b), "permission denied")]:
    C.refused("the application role cannot " + name, lambda sql=sql: app.execute(sql), expect)
app.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1), (%s, %s, 1)", (a, b, b, c3))
C.refused("a link's end cannot be changed in place (application role: the column is not granted)", lambda: app.execute("UPDATE link SET dst = %s WHERE src = %s AND kind = 1", (d4, a)), "permission denied")
def owner_moves():
    with su.transaction():
        su.execute("SELECT set_config('core.caller', %s, true)", (T,)); su.execute("UPDATE link SET dst = %s WHERE src = %s AND kind = 1", (d4, a))
C.refused("a link's end cannot be changed in place (the owner: refused by the trigger)", owner_moves, "cannot change")
for k, nm in ((MEMBER, "member"), (IN, "in")):
    C.refused("a %s link into 'all' is refused" % nm, lambda k=k: app.execute(ADD, (a, ALL, k)), "implicit")
    C.refused("a %s link to itself is refused" % nm, lambda k=k: app.execute(ADD, (a, a, k)), nm + " cycle")
C.refused("a 3-step member cycle is refused", lambda: app.execute(ADD, (c3, a, MEMBER)), "member cycle")
C.refused("the same three nodes closed with an `in` link: refused (a group is never filed in a collection)", lambda: app.execute(ADD, (c3, a, IN)), "never filed in a collection")   # the decision's own words (sql/access/decision.sql:166)
C.add("multi-row INSERT kept closure right", diff() == 0)
app.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (a, c3))
C.add("a link that is neither member nor in does not touch closure", diff() == 0 and w.one("SELECT count(*) FROM closure") == 3)
# one lock per kind, keyed per tie (sql/records/nesting.sql:20-23, 43-53): an open member write holds up neither an `in` write nor a member
# write of other records; it holds up a member write of the same two records
hold = w.session(T); hold.execute("BEGIN"); hold.execute("SELECT set_config('core.caller', %s, true)", (T,)); hold.execute(ADD, (M[20], M[21], MEMBER))
t = time.perf_counter(); app.execute(ADD, (M[22], M[23], IN)); in_ms = (time.perf_counter() - t) * 1000
res = {}
def second():
    c = w.session(T)
    try: c.execute(ADD, (M[21], M[20], MEMBER))
    except psycopg.Error as x: res["refused"] = x.sqlstate          # once the first commits it is a cycle
    c.close(); res["done"] = time.perf_counter()
o = w.session(T); t = time.perf_counter(); o.execute(ADD, (M[24], M[25], MEMBER)); other_ms = (time.perf_counter() - t) * 1000; o.close()
th = threading.Thread(target=second); th.start(); time.sleep(0.4); waited = th.is_alive(); hold.execute("COMMIT"); th.join(); hold.close()
C.add("one lock per kind, keyed per tie: beside an open member write, an `in` write and a member write of other records do not wait; one of the same two records waits, then is a cycle",
      in_ms < 200 and other_ms < 200 and waited and res.get("refused") == "23514", "in write %.1f ms; other member write %.1f ms; same pair waited: %s, then %s" % (in_ms, other_ms, waited, res.get("refused")))
app.execute("DELETE FROM link WHERE kind IN (1, 2, 5) AND src = ANY(%s)", (M,))
C.add("after delete: closure empty", w.one("SELECT count(*) FROM closure") == 0)

# --- 5. a group of 20,000 nested and un-nested; a chain 100 deep
big = [fid(n) for n in range(100000, 125001)]
t = time.perf_counter(); w.mk(T, "INSERT INTO node (id, body) SELECT x, 'n' FROM unnest(%s::uuid[]) x", (big,)); make_s = time.perf_counter() - t
G, PARENT, GP = big[0], big[1], big[2]
t = time.perf_counter(); app.execute("INSERT INTO link (src, dst, kind) SELECT x, %s, 1 FROM unnest(%s::uuid[]) x", (G, big[1000:21000])); bulk = time.perf_counter() - t
su.execute("ANALYZE closure")            # after a bulk membership change the planner needs fresh statistics
app.execute(ADD, (PARENT, GP, MEMBER))
def timed(sql, args, n=1):
    o = []
    for i in range(n):
        t = time.perf_counter(); app.execute(sql, args(i) if callable(args) else args); o.append((time.perf_counter() - t) * 1000)
    return o
add1 = timed(ADD, lambda i: (big[21000 + i], G, MEMBER), 50); rm1 = timed(DEL, lambda i: (big[21000 + i], G, MEMBER), 50)
nest, unnest = [], []
for i in range(5):
    nest += timed(ADD, (G, PARENT, MEMBER)); unnest += timed(DEL, (G, PARENT, MEMBER))
C.add("group of 20,000 nested and un-nested 5 times: 0 differences, equals the independent walk", diff() == 0 and same())
app.execute("DELETE FROM link WHERE kind = 1")
chain = timed(ADD, lambda i: (big[22000 + i], big[22001 + i], IN), 100)
depth = w.one("SELECT count(*) FROM closure WHERE node = %s AND kind = 5", (big[22000],))
C.add("chain of `in` links 100 deep: the bottom node has 100 ancestors, 0 differences", depth == 100 and diff() == 0, depth)
C.add("end: no node without a lasting change link", unruly(su) == 0)
med = lambda xs: round(sorted(xs)[len(xs) // 2], 2)
numbers = dict(churn_add_ms=dict(p50=round(pct(lat_add, .5), 3), p95=round(pct(lat_add, .95), 3), n=len(lat_add)),
               churn_remove_ms=dict(p50=round(pct(lat_del, .5), 3), p95=round(pct(lat_del, .95), 3), n=len(lat_del)),
               two_kinds_add_ms={("member" if k == 1 else "in"): round(pct(v, .5), 3) for k, v in lat2.items()},
               concurrent_8_writers_ops_per_s=round(16000 / conc_s),
               group_20000=dict(create_25001_nodes_s=round(make_s, 2), bulk_add_20000_s=round(bulk, 2), add_one_ms=med(add1), remove_one_ms=med(rm1), nest_ms=med(nest), unnest_ms=med(unnest)),
               chain_100_last_add_ms=round(chain[-1], 2),
               spike_numbers="earlier measurements (bigint, no rules, no record, no walls): add 0.27-0.38 ms, remove 0.23-0.33 ms, nest 20,000: 306-352 ms; time-ordered uuid: add 0.43 ms")
print(" / ".join(("ok " if r["ok"] else "RED ") + r["check"][:70] + ("" if r["ok"] else ": " + r["detail"][:200]) for r in C.rows), flush=True)   # every check, the reds with their words
finish("nesting", C, "closure: 0 differences after 10,000 churn + 10,000 two-kind + 16,000 concurrent operations; add %.2f ms, remove %.2f ms, nest 20,000: %s ms" %
       (numbers["churn_add_ms"]["p50"], numbers["churn_remove_ms"]["p50"], numbers["group_20000"]["nest_ms"]), numbers,
       "2,000 nodes all created by one caller who therefore may change both ends of every link; writes by core_app with rules, record and walls on "
       "(each link write also writes two record facts); one client for timings; synchronous_commit off")
