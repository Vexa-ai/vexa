"""Whether a record was changed by another hand than its maker's is read in the same pages whether the record was edited 200 times or
2,000, with bodies of about 1 KB. A record edited by its maker alone answers no, one with a single edit by somebody else answers yes; both are measured by
EXPLAIN (ANALYZE, BUFFERS), and the second size must stay within 1.25 x the first + 50 pages. A database without node_hand is
asked the way the packages ask it today: the record's edit facts, one by one."""
import json, os
from lib import *

w = World("core_hands"); C = Checks()
A, B = w.person(9861, "maker"), w.person(9862, "another hand")
new = lambda: w.run(A, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Card"}),))[0][0]
OWN, MIXED = new(), new()
w.link(A, B, MIXED, CHANGE)
PAD = "x" * int(os.environ.get("HANDS_PAD", "1000"))   # an edit fact holds the whole earlier body: its size is part of the cost
HAS_ROW = w.one("SELECT to_regclass('node_hand') IS NOT NULL")
ASK = ("""SELECT EXISTS (SELECT 1 FROM node_hand h WHERE h.node = %(n)s AND h.edits > 0
            AND h.by <> (SELECT c.holder FROM core_creator c WHERE c.node = %(n)s))""" if HAS_ROW else
       """SELECT EXISTS (SELECT 1 FROM fact f WHERE f.node = %(n)s AND f.source = 'core' AND f.body->>'kind' IS NULL
            AND f.body->>'op' = 'node.edit' AND f.by <> (SELECT c.holder FROM core_creator c WHERE c.node = %(n)s))""")

def edits(who, n, k):
    s = w.session(who)
    for i in range(k): s.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (json.dumps({"kind": "Card", "i": i, "text": PAD}), n))
    s.close()

def pages(n):
    with As(w.su, A) as c:
        c.execute("SET LOCAL jit = off")
        c.execute(ASK, {"n": n})                       # the first call reads the catalog: it is not the record's cost
        p = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + ASK, {"n": n}).fetchone()[0][0]
        got = c.execute(ASK, {"n": n}).fetchone()[0]
    return p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0), got

runs = {}
for size, add in ((200, 199), (2000, 1800)):
    for n in (OWN, MIXED): edits(A, n, add)
    if size == 200: edits(B, MIXED, 1)
    w.su.execute("ANALYZE")
    runs[size] = {"own": pages(OWN), "mixed": pages(MIXED)}
(o1, a1), (o2, a2) = runs[200]["own"], runs[2000]["own"]
(m1, b1), (m2, b2) = runs[200]["mixed"], runs[2000]["mixed"]
C.add("the answer: no for the maker's own record, yes once another hand edited it", (a1, a2, b1, b2) == (False, False, True, True), (a1, a2, b1, b2))
C.add("maker alone: 200 -> 2,000 edits reads the same pages", o2 <= 1.25 * o1 + 50, "%d -> %d pages" % (o1, o2))
C.add("one other hand: 200 -> 2,000 edits reads the same pages", m2 <= 1.25 * m1 + 50, "%d -> %d pages" % (m1, m2))
finish("hands", C, "other hands on a record, %s" % ("from its hands" if HAS_ROW else "from its edit facts"),
       {"own": [o1, o2], "mixed": [m1, m2], "row": HAS_ROW, "body": len(PAD)})
