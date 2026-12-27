"""Reading the change stream by position (core/sql/reading/stream-read.sql): a page costs its own rows, not the history behind it; a
reader that moves between the old stream and the new one loses nothing; at rest the listeners read next to nothing.

1. Pages. Axis: changes a reader has not read yet, 200 and 20,000 (a reader that was away). Line: its first page of 100 costs at most
   1.25 x the pages at 200, plus 50. The old stream reads the whole window of transactions before it takes a page, so it grows with them.
2. The move. Two writers, one transaction held open, a sequencer; a reader reads the old stream, moves to positions, reads, moves back,
   reads. Line: every fact read, none lost; none twice on the way to positions. Twice on the way back is counted and told.
3. The listener's question names what was written after its place; then at rest, ten listeners ask four times a second which nodes changed, the old way and the new, over a history of 20,000 facts.
Before the functions exist every line about them fails: that is the test red."""
import os, threading, time
from lib import *

DB = "core_stream_read"; C = Checks(); numbers = {}
w = World(DB); su = w.su
su.execute("CREATE EXTENSION IF NOT EXISTS pg_stat_statements")
w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A = w.person(1, "writer"); N, N2 = (w.run(A, "SELECT core_node_new('{\"kind\": \"Note\"}')::text")[0][0] for _ in (1, 2))
HAS = w.one("SELECT to_regprocedure('core_change_read(bigint,bigint,numeric,uuid[],integer)') IS NOT NULL"); numbers["present"] = HAS
FACT = "INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'note', 'n', g), 'mcp' FROM generate_series(1, %s) g RETURNING id"

def seq(): return su.execute("SELECT core_change_seq(10000)").fetchone()[0]
def write(c, n, node=None):
    ids = []
    for k in range(0, n, 1000): ids += [r[0] for r in c.execute(FACT, (node or N, min(1000, n - k))).fetchall()]
    return ids
def mark(c): return c.execute("SELECT h::text, t FROM core_stream_mark()").fetchone()
def old_page(c, lo, hi, t, after, lim): return [r[0] for r in c.execute("SELECT id FROM core_stream(%s::numeric, %s::numeric, %s, %s, NULL, %s)", (lo, hi, t, after, lim))]
def new_page(c, after, floor, lim):
    rows = c.execute("SELECT id, upto FROM core_change_read(%s, NULL, %s::numeric, NULL, %s)", (after, floor, lim)).fetchall()
    return [r[0] for r in rows if r[0] is not None], (rows[-1][1] if rows and rows[-1][1] is not None else after)
STREAM_BLKS = ("SELECT coalesce(sum(coalesce(heap_blks_hit, 0) + coalesce(heap_blks_read, 0) + coalesce(idx_blks_hit, 0) + coalesce(idx_blks_read, 0)), 0) "
               "FROM pg_statio_all_tables WHERE schemaname = 'public' AND (relname = 'fact' OR relname LIKE 'change%%')")
def pages(fn, n=5):   # blocks of fact and of the stream's tables only: what grows with history, not the access check or planning
    rd.execute("SELECT pg_stat_force_next_flush()"); su.execute("SELECT pg_stat_clear_snapshot()"); b0 = float(w.one(STREAM_BLKS))
    for _ in range(n): fn()
    rd.execute("SELECT pg_stat_force_next_flush()"); su.execute("SELECT pg_stat_clear_snapshot()")
    return round((float(w.one(STREAM_BLKS)) - b0) / n, 1)

# ---- 1. A page of 100 after 200 and after 20,000 changes not read yet
rd = w.session(A); wr = w.session(A)
for h in (200, 20000):
    seq(); lo, t = mark(rd); p0 = w.one("SELECT core_change_mark()") if HAS else 0
    write(wr, h); seq(); hi, _ = mark(rd)
    numbers["old_page_%d" % h] = pages(lambda: old_page(rd, lo, hi, t, 0, 100))
    numbers["new_page_%d" % h] = pages(lambda: new_page(rd, p0, None, 100)) if HAS else None
    numbers["new_got_%d" % h] = len(new_page(rd, p0, None, 100)[0]) if HAS else 0
a, b = numbers["new_page_200"], numbers["new_page_20000"]
C.add("a page of 100 after 20,000 unread changes costs what it costs after 200 (new: %s and %s pages; old: %s and %s)"
      % (a, b, numbers["old_page_200"], numbers["old_page_20000"]), HAS and b <= 1.25 * a + 50 and numbers["new_got_20000"] == 100, (a, b))

# ---- 2. Moving between the two ways, with writers beside, an open transaction and a reader away
HOLD_S = int(os.environ.get("HOLD_S", "20")); written, stop, errs = [], threading.Event(), []
def writer():
    c = w.session(A)
    while not stop.is_set():
        try: written.extend(write(c, 7)); time.sleep(0.005)
        except Exception as e: errs.append(repr(e)); return
    c.close()
def sequencer():
    c = connect(DB)
    while not stop.is_set(): c.execute("SELECT core_change_seq(10000)"); time.sleep(0.05)
    c.close()
print("pages", numbers, flush=True)
seq(); hold = w.session(A); hold.execute("SET idle_in_transaction_session_timeout = 0"); hold.execute("BEGIN"); held = write(hold, 3, N2)   # a record of its own: writers of one record wait for each other
lo, t = mark(rd); read = []
ts = [threading.Thread(target=writer) for _ in (1, 2)] + [threading.Thread(target=sequencer)]
for x in ts: x.start()
def old_read(lo, t):                      # the old reader, window by window, as records/changes.py reads
    hi, th = mark(rd); after = 0
    while True:
        got = old_page(rd, lo, hi, t, after, 1000); read.extend(got)
        if len(got) < 1000: return hi, th
        after = got[-1]
def new_read(after, floor):
    while True:
        got, upto = new_page(rd, after, floor if after < (moves.get("floor_upto") or 0) else None, 1000); read.extend(got)
        if upto == after: return after
        after = upto
def to_pos(lo):                           # asked again while a committed row below lo waits to be numbered
    while True:
        r = rd.execute("SELECT after, floor::text, upto FROM core_change_from(%s::numeric)", (lo,)).fetchone()
        if r[0] is not None: return r
        time.sleep(0.1)
moves = {}
for _ in range(int(HOLD_S / 4)):          # old, away, old
    lo, t = old_read(lo, t); time.sleep(1)
if HAS:
    after, floor, moves["floor_upto"] = to_pos(lo); moves["to_pos"] = after
    for _ in range(int(HOLD_S / 4)): after = new_read(after, floor); time.sleep(1)
    back = lambda: rd.execute("SELECT core_change_back(%s, %s::numeric)::text", (after, floor if after < moves["floor_upto"] else None)).fetchone()[0]
    moves["back_while_open"] = back()     # NULL: the open transaction holds the reader on positions
    hold.execute("COMMIT"); hold.close()
    for _ in range(100):                  # writers still beside it
        after = new_read(after, None); lo = back()
        if lo is not None: break
    t = mark(rd)[1]; moves["to_tx"] = lo; moves["read_before_back"] = len(read)
    for _ in range(int(HOLD_S / 4)): lo, t = old_read(lo, t); time.sleep(1)
else: hold.execute("COMMIT"); hold.close()
stop.set()
for x in ts: x.join()
seq(); lo, t = old_read(lo, t)
allw = set(written) | set(held); lost = allw - set(read); dup = len(read) - len(set(read))
numbers["move"] = {"written": len(allw), "read": len(read), "lost": len(lost), "twice": dup, "errors": errs[:2], "places": moves}
C.add("moving to positions and back, beside writers and an open transaction: %d facts, none lost" % len(allw), HAS and not errs and not lost, len(lost))
C.add("none read twice (%d)" % dup, HAS and dup == 0, dup)

# ---- 3. The listener's question with new numbers after its place, then at rest
if HAS:
    app = connect(DB, "core_app", APP_PW); p0 = app.execute("SELECT core_change_mark()").fetchone()[0]
    write(wr, 50); seq()
    try: got = app.execute("SELECT hi, nodes::text[], whole FROM core_change_nodes(%s, 1000)", (p0,)).fetchone()
    except Exception as e: got = (None, None, repr(e)[:120])
    app.close(); numbers["nodes_after_new"] = {"from": p0, "answer": got}
    C.add("the listener's question names the record written after its place", got[1] is not None and N in got[1] and got[0] > p0, numbers["nodes_after_new"])
else: C.add("the listener's question names the record written after its place", False, "no stream by position")
# ---- 3. At rest: ten listeners, four times a second, over a history of 20,000 facts
REST_S = int(os.environ.get("REST_S", "20"))
def rest(sql, arg):
    """ten listeners, each on a session of its own as a listener holds one for the life of its process. A session's first call also reads
    the catalog into its own cache (about fifty pages, once a session): counted apart, so a call's own pages are what the line judges"""
    stop2, ready = threading.Event(), threading.Barrier(11)
    like = (sql.split("(")[0] + "%",)
    count = lambda: [float(x) for x in su.execute("SELECT coalesce(sum(calls), 0), coalesce(sum(shared_blks_hit + shared_blks_read), 0) "
                                                   "FROM pg_stat_statements WHERE toplevel AND query LIKE %s", like).fetchone()]
    def one():
        c = connect(DB, "core_app", APP_PW); c.execute(sql, (arg(c), 1000)); ready.wait(); ready.wait()
        while not stop2.is_set(): c.execute(sql, (arg(c), 1000)); time.sleep(0.25)
        c.close()
    su.execute("SELECT pg_stat_statements_reset()")
    th = [threading.Thread(target=one) for _ in range(10)]
    for x in th: x.start()
    ready.wait(); n0, p0 = count(); su.execute("SELECT pg_stat_statements_reset()"); ready.wait()
    time.sleep(REST_S); stop2.set()
    for x in th: x.join()
    n, p = count()
    return {"calls": int(n), "pages": p, "pages_per_s": round(p / REST_S, 1), "per_call": round(p / max(n, 1), 2), "first_call_of_a_session": round(p0 / max(n0, 1), 1)}
seq(); numbers["rest_old"] = rest("SELECT * FROM core_stream_changes(%s::numeric, %s)", lambda c: c.execute("SELECT h FROM core_stream_mark()").fetchone()[0])
numbers["rest_new"] = rest("SELECT * FROM core_change_nodes(%s, %s)", lambda c: c.execute("SELECT core_change_mark()").fetchone()[0]) if HAS else None
# a call at rest reads its index and the mark: 2.09 pages a call measured on the readers by position alone, so the bound stands there
C.add("at rest, ten listeners read at most 2.1 pages a call by position", HAS and numbers["rest_new"]["per_call"] <= 2.1, numbers["rest_new"])
print("numbers", numbers, flush=True)
finish("stream_read", C, "stream by position: page of 100 after 200/20,000 unread: new %s/%s pages, old %s/%s; move lost %s, twice %s"
       % (a, b, numbers["old_page_200"], numbers["old_page_20000"], numbers["move"]["lost"], numbers["move"]["twice"]),
       numbers, "PostgreSQL on a test server, invented facts on one record")
