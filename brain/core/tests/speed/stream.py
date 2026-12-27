"""The change stream (core/sql/reading/stream.sql): an open transaction holds back only its own facts, and the stream's cost does not follow
the history behind it.

Axis: facts committed after the oldest open transaction, 200 and 2,000. One session opens a transaction and writes one fact; others commit
the facts one by one. Line: the stream has every one of them readable while that transaction is still open (the old window [lo, xmin) of
reading/changes.sql has none), and the held fact comes after them all once it commits. Then two writers and two sequencers race for 30 s
with a reader that reads "pos > the last one read": every fact is read once, none lost, none twice. Then the price: pages of the
sequencer with nothing to do, on a warm connection, at a history of 200 and 2,000 facts (at most one page), and what a write of 1 and of
500 facts costs, in pages and rows. Before the stream exists every line about it fails: that is the test red."""
import os, random, threading, time
from lib import *

DB = "core_stream"; C = Checks(); numbers = {}
w = World(DB); su = w.su
su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements"); su.execute("ALTER DATABASE %s SET track_functions = 'all'" % DB)
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A = w.person(1, "writer"); N = w.run(A, "SELECT core_node_new('{\"kind\": \"Note\"}')::text")[0][0]
H = w.run(A, "SELECT core_node_new('{\"kind\": \"Note\"}')::text")[0][0]   # the open transaction's own record: a writer of one record waits for another
HAS = w.one("SELECT to_regprocedure('core_change_seq(integer)') IS NOT NULL"); numbers["stream_present"] = HAS
FACT = "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'note', 'n', g), 'mcp' FROM generate_series(1, %s) g RETURNING id"

def writer():
    c = w.session(A); return c
def seq(c=None): return (c or su).execute("SELECT core_change_seq(10000)").fetchone()[0] if HAS else 0
def top(): return w.one("SELECT coalesce((SELECT pos FROM change_top), 0)") if HAS else 0
def new_after(p, ids):
    if not HAS: return 0
    return w.one("SELECT count(*) FROM change WHERE pos > %s AND id = ANY (%s)", (p, ids))
def old_window(lo, ids):   # what core_stream can read now: the facts of transactions in [lo, xmin)
    return w.one("SELECT count(*) FROM fact WHERE tx >= %s::text::xid8 AND tx < pg_snapshot_xmin(pg_current_snapshot()) AND id = ANY (%s)", (lo, ids))

# ---- 1. One open transaction while n facts commit
for n in (200, 2000):
    seq(); p0 = top(); lo = w.one("SELECT h::text FROM core_stream_mark()")
    hold = writer(); hold.execute("SET idle_in_transaction_session_timeout = 0"); hold.execute("BEGIN"); held = hold.execute(FACT, (H, 1)).fetchone()[0]
    c = writer(); ids = [c.execute(FACT, (N, 1)).fetchone()[0] for _ in range(n)]; c.close()
    seq(); got, old = new_after(p0, ids), old_window(lo, ids)
    hold.execute("COMMIT"); hold.close(); seq()
    last = w.one("SELECT pos FROM change WHERE id = %s", (held,)) if HAS else None
    top_of_rest = w.one("SELECT max(pos) FROM change WHERE id = ANY (%s)", (ids,)) if HAS else None
    numbers["open_%d" % n] = {"new_stream": got, "old_window": old, "held_pos": last, "others_top": top_of_rest}
    C.add("%d facts committed after an open transaction: the stream has all %d readable (the old window: %d)" % (n, n, old), got == n, got)
    C.add("%d: the held fact, once committed, comes after them all" % n, last is not None and top_of_rest is not None and last > top_of_rest, (last, top_of_rest))

# ---- 2. Two writers and two sequencers for 30 s, one reader by position
written, read, stop, errs = [], [], threading.Event(), []
all_numbered = threading.Event()   # the last pass is over: the reader may stop once it finds nothing more
def write_loop(k):
    c = writer(); r = random.Random(k)
    while not stop.is_set():
        try: written.extend(x[0] for x in c.execute(FACT, (N, r.randint(1, 20))).fetchall())
        except Exception as e: errs.append(repr(e)); return
    c.close()
def seq_loop():
    c = connect(DB)
    while not stop.is_set():
        try: seq(c); time.sleep(0.05)
        except Exception as e: errs.append(repr(e)); return
    c.close()
def read_loop():
    c = connect(DB); after = top()
    while True:
        done = all_numbered.is_set()
        rows = c.execute("SELECT pos, id FROM change WHERE pos > %s ORDER BY pos LIMIT 5000", (after,)).fetchall() if HAS else []
        read.extend(r[1] for r in rows); after = rows[-1][0] if rows else after
        if done and not rows: break
        time.sleep(0.02)
    c.close()
S = int(os.environ.get("STREAM_S", "30"))
ts = [threading.Thread(target=write_loop, args=(k,)) for k in (1, 2)] + [threading.Thread(target=seq_loop) for _ in (1, 2)]
rd = threading.Thread(target=read_loop)
for t in ts: t.start()
rd.start(); time.sleep(S); stop.set()
for t in ts: t.join()
seq(); seq(); all_numbered.set(); rd.join(timeout=30)
lost, twice = len(set(written) - set(read)), len(read) - len(set(read))
numbers["race"] = {"seconds": S, "written": len(written), "read": len(read), "lost": lost, "twice": twice, "errors": errs[:3]}
C.add("two writers and two sequencers for %d s: %d facts written, every one read once" % (S, len(written)),
      written and not errs and lost == 0 and twice == 0 and len(read) == len(written), numbers["race"])
if HAS: C.add("the stream agrees with the facts after the race (core_change_check)", w.one("SELECT core_change_check()") == 0, w.one("SELECT core_change_check()"))

# ---- 3. The price
def stat(sql_like):
    r = su.execute("SELECT coalesce(sum(calls), 0), coalesce(sum(shared_blks_hit + shared_blks_read), 0), coalesce(sum(shared_blks_dirtied), 0) "
                   "FROM pg_stat_statements WHERE query LIKE %s AND toplevel", (sql_like,)).fetchone()
    return r
def idle_pages(c):
    for _ in range(10): c.execute("SELECT core_change_seq(5000)")          # warm: plans cached, as the leader's own long session
    su.execute("SELECT pg_stat_statements_reset()")
    for _ in range(100): c.execute("SELECT core_change_seq(5000)")
    calls, blks, _ = stat("SELECT core_change_seq%")
    return round(blks / max(calls, 1), 2)
for h in (200, 2000):
    c = writer(); c.execute(FACT, (N, max(h - w.one("SELECT count(*) FROM fact WHERE node = %s", (N,)), 0))); c.close()
    seq()
    if HAS: su.execute("VACUUM change_in")
    c = connect(DB, "core_app", APP_PW)
    pages = idle_pages(c) if HAS else None; c.close(); numbers["idle_seq_pages_at_%d" % h] = pages
    C.add("the sequencer with nothing to do reads at most one page on a warm connection (history %d)" % h, pages is not None and pages <= 1, pages)
c = writer(); c.execute(FACT, (N, 50)); c.close()           # dead rows in change_in, before any vacuum
c = connect(DB, "core_app", APP_PW); seq(); numbers["idle_seq_pages_unvacuumed"] = idle_pages(c) if HAS else None; c.close()
for k in (1, 500):
    c = writer(); su.execute("SELECT pg_stat_statements_reset()")
    for _ in range(20): c.execute(FACT.replace("generate_series(1, %s)", "generate_series(1, %d)" % k), (N,))
    calls, blks, dirt = stat("INSERT INTO fact%"); c.close()
    numbers["write_%d" % k] = {"pages": round(blks / max(calls, 1), 1), "dirtied": round(dirt / max(calls, 1), 1),
                               "rows_more": (k if HAS else 0), "sequencer_rows_later": (2 * k if HAS else 0)}
    seq()
print("numbers", numbers, flush=True)
su.close()
finish("stream", C, "stream: after an open transaction %s of 2,000 readable (old window %s); race %s written, %s lost, %s twice; idle sequencer %s page" %
       (numbers["open_2000"]["new_stream"], numbers["open_2000"]["old_window"], numbers["race"]["written"], lost, twice, numbers.get("idle_seq_pages_at_2000")),
       numbers, "PostgreSQL on bbb, invented facts on one record")
