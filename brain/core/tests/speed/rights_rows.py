"""rights_rows.py · what it costs, in pages, to learn that a right ended, and to end one, as the history of ended rights grows.

  python3 rights_rows.py [small] [large]        prints one line of JSON; exit 1 when a cost grows with the history
Two axes: a person who lost a right on many records, and a record on which many holders lost one. At each size: the pages of ending one
more right, of the question «did this holder lose a right here» as the history answers it (core_right_ended), and, where the table is
there, as its row answers it. A cost holds when the large one is at most twice the small one plus 50 pages.
"""
import json, os, re, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lc import *

SMALL, LARGE = (int(a) for a in (sys.argv[1:3] if len(sys.argv) > 2 else (20, 2000)))
rows_there = None

def pages(w, caller, sql, args=()):
    """shared pages read or hit by one statement, its triggers and the functions it calls"""
    with As(w.su, caller) as c:
        plan = "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql, args))
    m = re.search(r"Buffers: shared ([^\n]*)", plan)
    return sum(int(x) for x in re.findall(r"(?:hit|read)=(\d+)", m.group(1))) if m else 0

def act_pages(w, caller, sql, args):
    """a write is measured from inside one function call, so its AFTER triggers are counted with it"""
    w.su.execute("CREATE OR REPLACE FUNCTION pg_temp.act(q text) RETURNS int LANGUAGE plpgsql AS $$ BEGIN EXECUTE q; RETURN 1; END $$")
    return pages(w, caller, "SELECT pg_temp.act(%s)", (sql % tuple("'%s'" % a for a in args),))   # args are ids the test made

def measure(n):
    global rows_there
    w, op = world("speed_rights_rows_%d" % n)
    rows_there = w.one("SELECT to_regclass('right_end') IS NOT NULL")
    P, Z = person(w, 2, "P"), person(w, 3, "Z")
    notes = w.run(P, "SELECT core_node_new('{\"kind\": \"Note\", \"text\": \"n\"}')::text FROM generate_series(1, %s)", (n + 1,))
    notes = [r[0] for r in notes]
    holders = [person(w, 1000 + i, "h%d" % i) for i in range(n + 1)]
    with As(w.app, P) as c:                                       # a person's history: Z lost a right on n records
        c.execute("INSERT INTO link (src, dst, kind) SELECT %s, x::uuid, 2 FROM unnest(%s::text[]) x", (Z, notes[:n]))
        c.execute("DELETE FROM link WHERE src = %s AND kind = 2 AND dst = ANY (%s::uuid[])", (Z, notes[:n]))
    one = notes[n]                                                # a record's history: n holders lost a right on it
    with As(w.app, P) as c:
        c.execute("INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 2 FROM unnest(%s::text[]) x", (one, holders[:n]))
        c.execute("DELETE FROM link WHERE dst = %s AND kind = 2 AND src = ANY (%s::uuid[])", (one, holders[:n]))
    w.su.execute("VACUUM ANALYZE")
    w.link(P, Z, notes[n], SEE); w.link(P, holders[n], one, SEE)
    out = {
        "a person's history: end one more": act_pages(w, P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (Z, notes[n])),
        "a record's history: end one more": act_pages(w, P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (holders[n], one)),
        "a record's history: did it end, from history": pages(w, P, "SELECT core_right_ended(%s, %s, 2::smallint)", (holders[0], one)),
        "a person's history: did it end, from history": pages(w, P, "SELECT core_right_ended(%s, %s, 2::smallint)", (Z, notes[0])),
    }
    if rows_there:
        for axis, h, x in (("a record's history", holders[0], one), ("a person's history", Z, notes[0])):
            out[axis + ": did it end, from its row"] = pages(w, P, "SELECT removed_at IS NOT NULL FROM right_end WHERE holder = %s AND node = %s AND kind = 2", (h, x))
    return out

small, large = measure(SMALL), measure(LARGE)
# the answer from history is the old way, read only by the check of the rows and by a program that predates them: it grows by design
KNOWN = {"a record's history: did it end, from history", "a person's history: did it end, from history"}
grows = [k for k in small if large[k] > 2 * small[k] + 50 and k not in KNOWN]
print(json.dumps({"small": SMALL, "large": LARGE, "pages": {k: [small[k], large[k]] for k in small}, "grows": grows, "known": sorted(k for k in KNOWN if large.get(k, 0) > 2 * small.get(k, 0) + 50), "rows there": rows_there}))
sys.exit(1 if grows else 0)
