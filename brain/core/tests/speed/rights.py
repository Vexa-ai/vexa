"""Whether a person may see a record costs the same with 20 and with 2,000 ended rights behind them (decision 3: rights are rows; a missing
row closes). An owner gives a person `see` on many records and takes it back, as the application does it; the person keeps `see` on one
record. Pages of core_may_see as the person, on the kept record and on one taken back."""
import psycopg
from lib import *


def pages(w, caller, sql, args=None, before=None):
    """shared pages (hit + read) of one statement as the caller, through the application's login, jit off, rolled back;
    before: a statement run first in the same act, as the product would"""
    with w.app.transaction():
        w.app.execute("SELECT set_config('core.caller', %s, true)", (str(caller),)); w.app.execute("SET LOCAL jit = off")
        if before: w.app.execute(*before)
        w.app.execute(sql, args)                                    # once first: the pages of the read, not of compiling the function in a new session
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


w = World("core_speed_rights"); C = Checks()
O, A = w.person(1, "owner"), w.person(2, "holder")
KEPT = w.run(O, "SELECT core_node_new('{\"kind\":\"Note\",\"n\":\"kept\"}')")[0][0]
w.link(O, A, KEPT, SEE)


def ended(n):
    """n records more of the owner, each given to the holder and taken back -> one of them"""
    many(w, O, n, '{"kind":"Note","round":%(i)s}')
    ids = [r[0] for r in w.rows("SELECT n.id FROM node n WHERE n.by = %s AND n.body LIKE '%%round%%' "
                                 "AND NOT EXISTS (SELECT 1 FROM link l WHERE l.dst = n.id AND l.src = %s)", (O, A))]
    with As(w.app, O) as x:
        x.execute("INSERT INTO link (src, dst, kind) SELECT %s, unnest(%s::uuid[]), 2", (A, ids))
    with As(w.app, O) as x:
        x.execute("DELETE FROM link WHERE src = %s AND kind = 2 AND dst = ANY(%s::uuid[])", (A, ids))
    w.su.execute("VACUUM ANALYZE"); return ids[0]


def count(gone):
    return {"the kept record": pages(w, A, "SELECT core_may_see(%s)", (KEPT,)),
            "a record taken back": pages(w, A, "SELECT core_may_see(%s)", (gone,))}


gone = ended(20); small = count(gone)
C.add("the holder still sees the kept record", w.may(A, KEPT)); C.add("and not one taken back", not w.may(A, gone))
gone = ended(1980); large = count(gone)
for k in small: holds(C, k, small[k], large[k], "2,000 ended rights than at 20")
finish("speed_rights", C, "pages at 20 -> 2,000 ended rights: " + "; ".join("%s %d -> %d" % (k, small[k], large[k]) for k in small))
