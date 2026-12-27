"""When a record was last used, and which have gone stale. Three parts:
1. Openings: 1,000 openings of 100 records by 16 callers, each caller in a process of its own, so each sends its own batch (core_used).
   The first minute marks the 100 records and dirties a few pages; the next minute, the same openings again, changes no row.
2. The stale list of one kind (core_stale_of) reads the same pages with 10 stale records among 200 live ones of the kind as among 2,000:
   measured by EXPLAIN (ANALYZE, BUFFERS), the second within 1.25 x the first + 50 pages. A database without the kept days is asked the
   way it can be today: every head of the kind, its last revision and its newest statement.
3. The fill: USED_FILL_N records (default 100,000) with no day, filled by core_used_fill_more while another client edits 200 of them;
   then core_used_check() is 0. Its seconds are printed.
Beside them: an opening counts only for a record its caller may see; the mark is the worker's and the list the operator's; node_now's
check reads a stale record as live, and the life report counts it apart."""
import json, os, random, threading, time
import psycopg
from lib import *

w = World("core_used"); C = Checks()
OP = bootstrap("core_used", "olga@example.test")
A = w.person(9881, "writer"); B = w.person(9882, "stranger")
as_su = lambda who: w.su.execute("SELECT set_config('core.caller', %s, false)", (str(who),))
def refused(who, sql, p=None):
    try: w.run(who, sql, p); return False
    except psycopg.errors.InsufficientPrivilege: return True
KEPT = w.one("SELECT to_regprocedure('core_used(uuid[])') IS NOT NULL")
mk = lambda n, kind: [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', %s::text, 'i', g)::text)::text FROM generate_series(1, %s::int) g", (kind, n))]
plan = lambda sql, p=None: w.su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, p).fetchone()[0][0]["Plan"]
numbers = {"kept": KEPT}

# ---- 1. openings
recs = mk(100, "Note")
random.seed(7); opens = [(random.randrange(16), random.choice(recs)) for _ in range(1000)]
batches = [sorted({r for c, r in opens if c == k}) for k in range(16)]
def minute():
    """each caller's process sends what it gathered -> (records used today, rows written, pages dirtied). A checkpoint first, so
    that a page counts as dirtied only by these calls"""
    today = lambda: w.one("SELECT count(*) FROM node_now WHERE node = ANY (%s::uuid[]) AND used_on = current_date", (recs,))
    before = today(); w.su.execute("CHECKPOINT")
    dirtied = sum(plan("SELECT core_used(%s::uuid[])", (b,)).get("Shared Dirtied Blocks", 0) for b in batches)
    after = today()
    return after, after - before, dirtied
if KEPT:
    w.su.execute("UPDATE node_now SET used_on = current_date - 3 WHERE node = ANY (%s::uuid[])", (recs,))   # made days ago
    C.add("an opening by a caller who may not see the records counts for none", w.run(B, "SELECT core_used(%s::uuid[])", (recs,))[0][0] == 0
          and w.one("SELECT count(*) FROM node_now WHERE node = ANY (%s::uuid[]) AND used_on = current_date", (recs,)) == 0)
    as_su(A)
    marked, r1, d1 = minute(); again, r2, d2 = minute()
    C.add("1,000 openings of 100 records by 16 callers: every record reads as used today", marked == 100, marked)
    C.add("the first minute writes each record once and dirties a few pages", r1 == 100 and d1 <= 12, "%d rows, %d pages" % (r1, d1))
    C.add("the same openings in the next minute write nothing", r2 == 0 and d2 == 0, "%d rows, %d pages" % (r2, d2))
    numbers["openings"] = {"rows": [r1, r2], "pages_dirtied": [d1, d2]}
else:
    C.add("1,000 openings of 100 records by 16 callers: every record reads as used today", False, "no use of a record is kept")

# ---- 2. the stale list of one kind
old = mk(10, "Card")
if KEPT:
    w.run(None, "SELECT core_worker_ensure()"); WK = w.one("SELECT core_worker()::text")
    w.su.execute("INSERT INTO landed_kind (scope, kname, setup, spec) VALUES (%s, 'Card', %s, '{\"terms\": {\"stale_days\": 30}}')", (A, old[0]))
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('life_used', 'true') ON CONFLICT (key) DO UPDATE SET value = 'true'")
    w.su.execute("UPDATE node_now SET used_on = current_date - 40 WHERE node = ANY (%s::uuid[])", (old,))
    w.must(A, "INSERT INTO link (src, dst, kind) SELECT %s, x, 3 FROM unnest(%s::uuid[]) x", (OP, old))   # the operator sees these ten
    ASK = "SELECT * FROM core_stale_of('Card', 100)"; as_su(OP)
    C.add("only the worker marks and only the operator lists", refused(A, "SELECT core_stale_mark(10)") and refused(A, ASK)
          and refused(OP, "SELECT core_stale_mark(10)"))
else:
    w.su.execute("SET session_replication_role = replica")
    w.su.execute("UPDATE node SET at = now() - interval '40 days' WHERE id = ANY (%s::uuid[])", (old,))
    w.su.execute("SET session_replication_role = origin")
    ASK = """SELECT n.id FROM node_head h JOIN node n ON n.id = h.node
              WHERE h.kind = 'Card' AND greatest(n.at, (SELECT max(f.at) FROM fact f WHERE f.node = n.id AND f.source NOT LIKE 'core%%'))
                    < now() - interval '30 days'"""
runs = {}
for size, add in ((200, 200), (2000, 1800)):
    mk(add, "Card"); w.su.execute("ANALYZE")
    if KEPT: numbers["marked_%d" % size] = w.run(WK, "SELECT core_stale_mark(100)")[0][0]
    w.su.execute("SET jit = off"); n = len(w.rows(ASK)); p = plan(ASK)
    runs[size] = (n, p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0))
(n1, p1), (n2, p2) = runs[200], runs[2000]
C.add("the stale list of a kind names the 10 unused records, at 200 and at 2,000 live ones", (n1, n2) == (10, 10), (n1, n2))
C.add("200 -> 2,000 live records of the kind: the stale list reads the same pages", p2 <= 1.25 * p1 + 50, "%d -> %d pages" % (p1, p2))
numbers["stale_list_pages"] = [p1, p2]
if KEPT:
    C.add("node_now's check reads the stale records as live", w.one("SELECT core_node_now_check()") == 0)
    st = w.one("SELECT sum(stale) FROM core_report.life_report()")
    C.add("the life report counts the stale records apart", st == 10, st)
    w.run(A, "UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (old[0],))
    C.add("an edit makes a stale record live again", w.one("SELECT state FROM node_now WHERE node = %s", (old[0],)) == 1)

# ---- 3. the fill, racing with edits
if KEPT:
    N = int(os.environ.get("USED_FILL_N", "100000"))
    w.su.execute("SET session_replication_role = replica")     # records older than the step: no day, no trigger
    w.su.execute("INSERT INTO node (id, body, by) SELECT core_new_id(), json_build_object('kind', 'Bulk', 'g', g)::text, %s FROM generate_series(1, %s) g", (A, N))
    w.su.execute("INSERT INTO node_now (node, kind, first_by) SELECT id, 'Bulk', by FROM node WHERE body LIKE '%%\"Bulk\"%%'")
    w.su.execute("SET session_replication_role = origin")
    w.su.execute("UPDATE node_now SET used_on = NULL")           # and every record made above is as old as they are
    w.su.execute("DELETE FROM core_setting WHERE key IN ('used_on_filled', 'used_on_fill')"); w.su.execute("ANALYZE")
    bulk = random.sample(mk(200, "Card"), 200)
    w.su.execute("UPDATE node_now SET used_on = NULL WHERE node = ANY (%s::uuid[])", (bulk,))
    def edits():
        c = app_conn("core_used")
        for r in bulk: w.run(A, "UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (r,), c=c)
        c.close()
    t = threading.Thread(target=edits); t0 = time.monotonic(); t.start(); calls = 0
    while not w.one("SELECT core_used_filled()"):
        w.run(A, "SELECT core_used_fill_more(1000)"); calls += 1
    secs = time.monotonic() - t0; t.join()
    left = w.one("SELECT core_used_check()")
    C.add("the fill of %d records and more raced with 200 edits, then the check finds nothing" % N, left == 0, left)
    C.add("the 200 edited records read as used today", w.one("SELECT count(*) FROM node_now WHERE node = ANY (%s::uuid[]) AND used_on = current_date", (bulk,)) == 200)
    numbers.update(fill_records=N, fill_seconds=round(secs, 1), fill_calls=calls)
    print("fill: %d records in %.1f s, %d calls" % (N, secs, calls), flush=True)
finish("used", C, "last use and the stale list, %s" % ("kept" if KEPT else "as asked today"), numbers)
