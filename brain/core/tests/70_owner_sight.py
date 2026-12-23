"""70_owner_sight.py · security review (4) (schema step 48, core/sql/59-keep-landing.sql link_life_add). A kind-6 link (owned_by) needs the
caller to see its target. Hostile: granting the hidden target see on one's own node no longer lets the tie through."""
import json
from lib import *

w = World("core_keep_owner"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "operator"}))
with w.su.transaction(): w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(2, J({"kind": "Person", "name": "Ana"})); B = w.person(3, J({"kind": "Person", "name": "Ben"}))
def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
def tie(who, s, d):
    try: w.run(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 6)", (s, d)); return "done"
    except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0])
pg, own, other = mk(A, {"kind": "Page"}), mk(A, {"kind": "Company"}), mk(B, {"kind": "Company"})
C.add("0 Ana may not see Ben's company", w.run(A, "SELECT core_may_see(%s)", (other,))[0][0] is False)
w.link(A, other, pg, SEE)                                                       # Ana grants Ben's company see on her page
r = tie(A, pg, other)
C.add("1 HOSTILE: a tie to a target Ana may not see is refused (42501), though that target holds see on her page", r.startswith("42501"), r)
C.add("2 a tie to a target Ana may see lands", tie(A, pg, own) == "done")
w.link(B, A, other, SEE)
C.add("3 once Ben lets Ana see his company, the tie lands", tie(A, pg, other) == "done")
finish("70_owner_sight", C, "review (4): a kind-6 tie needs sight of its target; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"))
