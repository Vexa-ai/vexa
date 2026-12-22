"""F5 · erase leaves meters wrong (lifecycle-as-built § 3 F5).
13:56 deletes the usage facts the person wrote on others' gated nodes, and the limit fact of any Gate the person landed (written
by the lander, source `landed:…`, 21:174-175). The meter counts on insert only (09:39); erase clears meter rows only for erased
nodes (13:59). So `meter` no longer equals `meter_rebuilt` (09:51-57), and no core_*check reads meter_diff (28:21-22).
I1/I3 require: after the erase the counter equals its rebuild, and the Gate's limit survives a rebuild. Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f5")
P = person(w, 2, "P"); Q = person(w, 3, "Q")

# usage: Q's gated node, its limit written by the operator (only the operator writes a limit: 34-confirm.sql fact_reserved), P uses 3
GN = new(w, Q, {"kind": "Account", "name": "Q's account"}); w.link(Q, op, GN, CHANGE); w.link(Q, P, GN, CHANGE)
w.run(op, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'limits')", (GN, J({"meter": "bot", "limit": 10})))
w.run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (GN, J({"meter": "bot", "use": 3})))
# a Gate P landed: P's scope and setup, both co-owned by Q (so neither is in P's erase set), the Gate filed in the setup
S = new(w, P, {"kind": "Collection", "name": "P's scope"}); w.link(P, Q, S, CHANGE)
SU = new(w, P, {"kind": "Setup", "name": "gated", "version": 1}); w.link(P, Q, SU, CHANGE)
GT = new(w, P, {"kind": "Gate", "meter": "calls", "limit": 5}); w.link(P, Q, GT, CHANGE); w.link(P, GT, SU, IN)
w.link(P, S, SU, 110)
d0 = w.one("SELECT count(*) FROM meter_diff")
C.add("setup: the counters equal their rebuild before the erase", d0 == 0, d0)
C.add("setup: the landed Gate wrote its limit on the scope", w.one("SELECT lim FROM meter WHERE node = %s AND key = 'calls'", (S,)) == 5)

v0 = verify_faults(w)
st, rc = erase(w, P)
C.add("setup: the erase ran", st == "done", (st, rc))
d1 = w.rows("SELECT node::text, key, used, lim FROM meter_diff ORDER BY 1, 2, 3")
C.add("F5: after the erase every counter equals its rebuild from the facts (meter_diff empty)", d1 == [], num("0 rows", "%d rows: %s" % (len(d1), d1)))
used = w.one("SELECT used FROM meter WHERE node = %s AND key = 'bot'", (GN,)); reb = w.one("SELECT coalesce((SELECT used FROM meter_rebuilt WHERE node = %s AND key = 'bot'), 0)", (GN,))
C.add("F5: the account's counter agrees with its usage facts", used == reb, num("counter == rebuild", "counter %s, rebuild %s" % (used, reb)))
lim_r = w.one("SELECT (SELECT lim FROM meter_rebuilt WHERE node = %s AND key = 'calls')", (S,))
C.add("F5: a rebuild keeps the landed Gate's limit", lim_r == 5, num("limit 5", "limit %s" % lim_r))
v1 = verify_faults(w)
C.add("F5: verify reports the difference", len(d1) == 0 or v1 > v0, num("> %d faults" % v0, "%d faults" % v1))
numbers.update(meter_diff_rows=len(d1), counter=used, rebuild=reb, rebuilt_gate_limit=lim_r, verify_faults=[v0, v1])

finish("44_lc_f5_meter", C, "F5: erase leaves meters that differ from their rebuild", numbers, "one fresh database on the stand; acts as core_app")
