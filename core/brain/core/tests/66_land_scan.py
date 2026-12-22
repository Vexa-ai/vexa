"""66_land_scan.py · (schema step 48, core/sql/59-keep-landing.sql b2_land_kinds). A Kind/2 landed in refuse mode reads every node
of its kind in the scope as the core's owner. Its refusal must not name or count a node the lander may not see: hostile, Ben's node
on "all" that Ana may not see and that misses Ana's declaration still refuses her landing, but its id never reaches her."""
import json, re
from lib import *

w = World("core_keep_land"); C = Checks(); J = json.dumps
A = w.person(1, J({"kind": "Person", "name": "Ana"})); B = w.person(2, J({"kind": "Person", "name": "Ben"}))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))          # "all", made by Ana, so Ana lands on it
def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
def setup(name, *decls):
    s = mk(A, {"kind": "Setup", "name": name, "version": 1, "shape": "Setup/1"})
    for d in decls: w.link(A, mk(A, d), s, IN)
    return s
def land(st):
    try:
        with As(w.app, A) as x: x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, st))
        return "done"
    except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0])
K2 = lambda name: {"kind": "Kind", "name": name, "shape": "Kind/2", "mode": "refuse", "fields": {"title": {}}}
U = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")

hid = mk(B, {"kind": "Widget", "color": 1})                                    # Ben's, misses (field color), Ana may not see it
C.add("0 Ana may not see Ben's node", w.run(A, "SELECT core_may_see(%s)", (hid,))[0][0] is False)
r1 = land(setup("w1", K2("Widget")))
C.add("1 HOSTILE: a miss Ana may not see still refuses her refuse-mode landing on «all» (23514)", r1.startswith("23514"), r1)
C.add("1 HOSTILE: the refusal names no id of it and counts none (0 you may see, empty list)", hid not in r1 and "(0 you may see: {})" in r1, r1)
mine = mk(A, {"kind": "Widget", "shade": 2})                                   # Ana's own miss
r2 = land(setup("w2", K2("Widget")))
C.add("2 with Ana's own miss too: refused, naming hers and counting 1, never Ben's", r2.startswith("23514") and mine in r2 and hid not in r2
      and "(1 you may see: {%s})" % mine in r2, r2)
C.add("2 the words are the same as with no hidden miss: only the ids Ana may see differ", U.sub("<id>", r1.replace("0 you may see: {}", "N")) ==
      U.sub("<id>", re.sub(r"1 you may see: \{[^}]*\}", "N", r2)), (r1, r2))
w.run(B, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Widget", "title": "t"}), hid))
w.run(A, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (J({"kind": "Widget", "title": "t"}), mine))
r3 = land(setup("w3", K2("Widget")))
C.add("3 with every Widget meeting it, the landing is written", r3 == "done", r3)
finish("66_land_scan", C, "a refuse-mode landing names and counts only misses the lander may see; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"))
