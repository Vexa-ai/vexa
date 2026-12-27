"""An erase locks only what it erases, and leaves nothing of it behind.

ROUNDS rounds (20). In each, a person E with RECORDS records (200) is erased while WRITERS writers (12) write at once: all but two on
their own records, which must never wait for a lock longer than WAIT_MS; two as E itself on E's records, as one person in another window. A write on E's record either lands before the erase locks it (and goes with it) or waits and is refused; both are counted
by what the writer saw. After each round the drain runs as the leader runs it, until it says nothing is queued; then every uuid column
of every table of the core's schemas is asked for any id of E's records: there must be none, and E itself only as its tombstone and
receipt. The counts' rows of an erase are work that ends with the next drain; with the counts' fill half done they wait until the fill
has passed them, and how long that takes is printed.
Then: the application's role may not read or write core_erasing, nor switch a trigger off; two people erased at the same moment; an
erase beside an install; an erase cut in the middle (cancelled, and rolled back after it returned) leaves every table as it was."""
import json, os, sys, threading, time
import psycopg

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "packages"))
from any_depth import ALL_CHANGES, package
from release_written import *

ROUNDS, RECORDS, WRITERS = int(os.environ.get("ROUNDS", "20")), int(os.environ.get("RECORDS", "200")), int(os.environ.get("WRITERS", "12"))
WAIT_MS = 50     # a lock wait longer than this is refused; time on the processor is not a wait
B = Brain("core_erase_beside"); w = B.w; op = B.op; C = Checks(); J = json.dumps
new = lambda me, body, c=None: str(w.run(me, "SELECT core_node_new(%s)", (J(body),), c=c)[0][0])
W = [w.person(9801 + i, J({"kind": "Person", "name": "writer %d" % i})) for i in range(WRITERS)]
own = {p: new(p, {"kind": "Card", "name": "own"}) for p in W}
UUIDS = w.rows("""SELECT c.table_schema, c.table_name, c.column_name, c.data_type FROM information_schema.columns c
                   JOIN information_schema.tables t USING (table_schema, table_name)
                  WHERE t.table_type = 'BASE TABLE' AND c.table_schema NOT IN ('pg_catalog', 'information_schema')
                    AND (c.data_type = 'uuid' OR c.udt_name = '_uuid')""")


ERASING = "(SELECT count(*) FROM core_erasing)" if w.one("SELECT to_regclass('core_erasing')") else "0"


def drained():
    """drains as the leader does after a call that left work, until one says nothing is queued -> how many calls"""
    n = 0
    while True:
        n += 1
        if w.one("SELECT queued FROM core_search_drain(200, 150)") == 0 or n >= 100: return n


def left_of(ids):
    """every row of every table that names one of ids, as 'table.column: n'"""
    out = []
    for s, t, col, typ in UUIDS:
        q = "SELECT count(*) FROM %s.%s WHERE %s %s" % (s, t, col, "= ANY (%s::uuid[])" if typ == "uuid" else "&& %s::uuid[]")
        n = w.one(q, (ids,))
        if n: out.append("%s.%s: %d" % (t, col, n))
    return out


def snapshot():
    return w.rows("""SELECT (SELECT md5(string_agg(id::text || body || rev, ',' ORDER BY id)) FROM node),
                            (SELECT md5(string_agg(concat_ws('/', src, dst, kind, until), ',' ORDER BY src, dst, kind)) FROM link),
                            (SELECT md5(string_agg(concat_ws('/', id, node, by, body), ',' ORDER BY id)) FROM fact),
                            %s""" % ERASING)[0]


def writer(p, target, seen, n):
    c = w.session(p if target is None else target[0]); c.execute("SET lock_timeout = '%dms'" % (WAIT_MS if target is None else 10000))
    for i in range(n):
        t0 = time.perf_counter()
        try:
            if target is None: c.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Card", "name": "w%d" % i}), own[p]))
            else: c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'note')", (target[1], J({"said": i})))
            seen.append(("done", time.perf_counter() - t0))
        except psycopg.Error as e:
            seen.append(("refused: " + str(e).split("\n")[0][:90], time.perf_counter() - t0))
    c.close()


worst, beside_refused, kinds = 0.0, [], {}
for r in range(ROUNDS):
    E = w.person(9900 + r, J({"kind": "Person", "name": "erased %d" % r}))
    mine = [new(E, {"kind": "Card", "name": "mine %d" % i}) for i in range(RECORDS)]
    seen = {p: [] for p in W}
    ts = [threading.Thread(target=writer, args=(p, (E, mine[i]) if i < 2 else None, seen[p], 15)) for i, p in enumerate(W)]
    [t.start() for t in ts]; time.sleep(0.02)
    res = w.act(E, "SELECT core_erase_self(%s)", ("beside:%d" % r,)); [t.join() for t in ts]
    C.add("round %d: the erase ran beside %d writers" % (r, WRITERS), res == "seen", res)
    for p in W[2:]:
        worst = max([worst] + [s for _, s in seen[p]]); beside_refused += [o for o, _ in seen[p] if o != "done"]
    for p in W[:2]:
        for o, _ in seen[p]: kinds[o] = kinds.get(o, 0) + 1
    drained()
    gone = left_of(mine)
    C.add("round %d: no row in any table names an erased record" % r, not gone, gone)
    C.add("round %d: the erased person is left only as the tombstone" % r,
          w.one("SELECT body FROM node WHERE id = %s", (E,)) == '{"kind":"Erased"}'
          and w.one("SELECT count(*) FROM link WHERE (src = %s OR dst = %s) AND NOT (src = dst AND kind = 3)", (E, E)) == 0)
C.add("writers on other records never waited for a lock past %d ms" % WAIT_MS, not beside_refused,
      "longest statement %.3f s; refused %d, %s" % (worst, len(beside_refused), beside_refused[:2]))
C.add("a writer on an erased record saw it written before the erase, or refused after", set(kinds) <= {"done"} | {k for k in kinds if k.startswith("refused")}, kinds)
C.add("no row of core_erasing outlives its erase", w.one("SELECT " + ERASING) == 0)

# the application's role cannot lift a guard
P = w.person(9990, J({"kind": "Person", "name": "tries"})); rec = new(P, {"kind": "Card", "name": "kept"})
for what, sql in (("write core_erasing", "INSERT INTO core_erasing VALUES (pg_current_xact_id(), '%s', true)" % P),
                  ("read core_erasing", "SELECT * FROM core_erasing"),
                  ("switch a guard off", "ALTER TABLE fact DISABLE TRIGGER fact_no_change"),
                  ("delete a fact", "DELETE FROM fact WHERE node = '%s'" % rec)):
    got = w.act(P, sql); C.add("the application may not " + what, got.startswith("refused"), got)

# two at once; beside an install
A, Bp = (w.person(9991 + i, J({"kind": "Person", "name": "both %d" % i})) for i in range(2))
for x in (A, Bp): [new(x, {"kind": "Card", "name": "of both"}) for _ in range(20)]
two = w.race([(A, "SELECT core_erase_self('a')", None), (Bp, "SELECT core_erase_self('b')", None)])
C.add("two people erased at the same moment", two == ["ok", "ok"], two)
I = w.person(9993, J({"kind": "Person", "name": "beside an install"})); [new(I, {"kind": "Card", "name": "x"}) for _ in range(20)]
put = lambda ver: ("SELECT core_apply(%s::json, only_try => false, only_these => %s, at => %s)", (J([package("Beside", "Signal", ver=ver)]), ALL_CHANGES, ALL))
w.run(op, *put("1.0.0"))
sql, args = put("1.0.1"); both = w.race([(op, sql, args), (I, "SELECT core_erase_self('i')", None)])
C.add("an erase beside an install: both done", both == ["ok", "ok"], both)

# cut in the middle
K = w.person(9994, J({"kind": "Person", "name": "cut"})); [new(K, {"kind": "Card", "name": "c%d" % i}) for i in range(300)]
before = snapshot()
c = w.session(K); c.execute("SET statement_timeout = '30ms'")
try: c.execute("SELECT core_erase_self('cut')"); cut = "ran whole"
except psycopg.Error as e: cut = str(e).split("\n")[0][:80]
c.close()
C.add("an erase cancelled in the middle leaves every table as it was", snapshot() == before, cut)
try:
    with As(w.app, K) as x: x.execute("SELECT core_erase_self('cut2')"); raise RuntimeError("rolled back")
except RuntimeError: pass
C.add("an erase rolled back after it returned leaves every table as it was", snapshot() == before)
# with the counts' fill half done, an erase's count rows wait until the fill has passed them
w.su.execute("DELETE FROM core_setting WHERE key = 'life_count_fill'"); w.su.execute("SELECT core_life_fill_more(0)")
H = w.person(9995, J({"kind": "Person", "name": "half"})); late = [new(H, {"kind": "Card", "name": "h%d" % i}) for i in range(RECORDS)]
w.act(H, "SELECT core_erase_self('half')")
t0, calls, waited = time.monotonic(), 0, left_of(late)
while left_of(late) and calls < 2000: calls += drained()
half = {"rows_right_after": waited, "drain_calls": calls, "seconds": round(time.monotonic() - t0, 2)}
C.add("with the counts' fill half done, the erased ids leave when the fill passes them", not left_of(late) and w.one("SELECT core_life_filled()"), half)
finish("erase_beside", C, "%d rounds of an erase beside %d writers; longest wait beside %.3f s" % (ROUNDS, WRITERS, worst),
       {"rounds": ROUNDS, "writers": WRITERS, "longest_wait_s": round(worst, 3), "on_erased": kinds, "half_done_fill": half})
