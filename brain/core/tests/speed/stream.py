"""The change stream, by position (decision 4): an open act holds back only its own facts; a page costs its own rows, not what the reader
has not read yet; a page holds at most lim facts, also of one act that wrote a thousand; nothing is skipped, nothing is read twice.
The reader is the person who wrote the records, through the application's login (core_change_read); the sequencer runs as the worker does."""
import json
import psycopg
from lib import *


def pages(w, caller, sql, args=None, before=None):
    """shared pages (hit + read) of one statement as the caller, through the application's login, jit off, rolled back;
    before: a statement run first in the same act, as the product would"""
    with w.app.transaction():
        w.app.execute("SELECT set_config('core.caller', %s, true)", (str(caller),)); w.app.execute("SET LOCAL jit = off")
        if before: w.app.execute(*before)
        plan = w.app.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, args).fetchone()[0][0]["Plan"]
        raise psycopg.Rollback()
    return plan.get("Shared Hit Blocks", 0) + plan.get("Shared Read Blocks", 0)


def holds(C, name, small, large, axis):
    """the line of every growth test: the large size reads no more than 1.25 x the small + 50 pages"""
    C.add("%s reads no more at %s" % (name, axis), large <= 1.25 * small + 50, "%d -> %d pages" % (small, large))


def many(w, caller, n, body):
    """n records made by the caller in one act, as one import through the application; body is a format() text of i"""
    with As(w.app, caller) as x:
        x.execute("SELECT core_node_new(format(%s, i)) FROM generate_series(1, %s) i", (body.replace("%(i)s", "%s"), n))
    w.su.execute("VACUUM ANALYZE")


w = World("core_speed_stream"); C = Checks()
A, B = w.person(1, "writer"), w.person(2, "other writer")


def sequence():
    """the sequencer's passes until nothing waits, as the worker runs them"""
    while w.run(None, "SELECT core_change_seq(10000)")[0][0] > 0: pass


def top(): return w.run(A, "SELECT core_change_mark()")[0][0]


def read_all(caller, after):
    """every position after `after`, page by page of 100, as a reader goes on from its place -> (fact ids, largest page)"""
    ids, largest = [], 0
    while True:
        rows = w.run(caller, "SELECT pos, id, upto FROM core_change_read(%s, NULL, NULL, 100)", (after,))
        page = [r[1] for r in rows if r[1] is not None]; ids += page; largest = max(largest, rows[-1][0] or 0)
        if rows[-1][2] is None: return ids, largest
        after = rows[-1][2]


# 1. an open act holds back only itself
sequence(); start = top()
held = w.session(B); held.execute("BEGIN"); held.execute("SELECT core_node_new('{\"kind\":\"Note\",\"n\":\"held\"}')")
many(w, A, 200, '{"kind":"Note","n":%(i)s}'); sequence()
seen, _ = read_all(A, start)
C.add("the facts committed after an open act are readable while it stays open", len(seen) >= 200, "%d read" % len(seen))
held.execute("COMMIT"); held.close(); sequence()
after_held = w.run(B, "SELECT pos FROM core_change_read(%s, NULL, NULL, 1000) WHERE id IS NOT NULL", (start,))
C.add("the held fact comes after all of them once its act commits", after_held and min(r[0] for r in after_held) > start + len(seen),
      "first held position %s" % (after_held and min(r[0] for r in after_held)))

# 2. a page costs its own rows, not the history the reader has not read
first = lambda after: pages(w, A, "SELECT * FROM core_change_read(%s, NULL, NULL, 100)", (after,))
mark = top(); many(w, A, 200, '{"kind":"Note","m":%(i)s}'); sequence(); small = first(mark)
mark = top(); many(w, A, 2000, '{"kind":"Note","m":%(i)s}'); sequence(); large = first(mark)
holds(C, "the first page of 100", small, large, "2,000 unread than at 200")

# 3. one act of 1,000 records is read in pages of at most 100 facts, each fact once
mark = top(); many(w, A, 1000, '{"kind":"Note","big":%(i)s}'); sequence()
ids, largest = read_all(A, mark)
written = w.one("SELECT count(*) FROM change WHERE pos > %s", (mark,))
C.add("a page of one large act holds at most lim facts", largest <= 100, "largest page %d" % largest)
C.add("every fact of it is read, and none twice", len(ids) == len(set(ids)) == written, "%d read of %d" % (len(ids), written))

finish("speed_stream", C, "first page at 200 -> 2,000 unread: %d -> %d pages" % (small, large))
