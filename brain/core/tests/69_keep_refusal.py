"""69_keep_refusal.py · security review (3) (schema step 48, core/sql/59-keep-landing.sql node_end_restrict). The refusal of an end of a
kept node names only the keeping sources the caller may see. Hostile: a source the caller may not see changes neither the count nor
the words of the refusal, and its id never reaches the caller."""
import json, re
from lib import *

w = World("core_keep_refusal"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "operator"}))
with w.su.transaction(): w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A = w.person(2, J({"kind": "Person", "name": "Ana"})); B = w.person(3, J({"kind": "Person", "name": "Ben"}))
def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
def end(who, n):
    try: w.run(who, "SELECT core_end(%s, 'person')", (n,)); return "done"
    except psycopg.Error as e: return "%s %s" % (e.sqlstate, str(e).split("\n")[0])
U = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
T1, T2, T3 = (mk(A, {"kind": "Note", "n": i}) for i in (1, 2, 3))
K1, K2 = mk(A, {"kind": "Note"}), mk(A, {"kind": "Note"})
w.link(A, K1, T1, 7); w.link(A, K2, T2, 7)                                       # Ana's own keepers, which she sees
for t in (T2, T3): w.link(A, B, t, CHANGE)                                       # Ben may change T2 and T3, so he may keep them
H2, H3 = mk(B, {"kind": "Note"}), mk(B, {"kind": "Note"}); w.link(B, H2, T2, 7); w.link(B, H3, T3, 7)   # Ben's, hidden from Ana
r1, r2, r3 = end(A, T1), end(A, T2), end(A, T3)
C.add("1 each end is refused (23514): kept by Ana's source, by hers and Ben's hidden one, by Ben's hidden one alone",
      all(r.startswith("23514") for r in (r1, r2, r3)), (r1, r2, r3))
C.add("2 HOSTILE: no hidden source's id reaches Ana", H2 not in r2 and H3 not in r3, (r2, r3))
C.add("2 HOSTILE: T2's refusal (one hidden source) reads exactly as T1's (none), ids aside", U.sub("<id>", r1) == U.sub("<id>", r2), (r1, r2))
C.add("2 HOSTILE: no count of sources and no link kind in the words", not re.search(r"\d+ live source|may not see|keeps|110", r2), r2)
C.add("3 the source Ana may see is named", K2 in r2 and K1 in r1, (r1, r2))
C.add("3 kept only by a hidden source: refused, naming none (an empty list)", "the ones you may see: {};" in r3, r3)
finish("69_keep_refusal", C, "review (3): the keep refusal names only sources the caller may see; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"))
