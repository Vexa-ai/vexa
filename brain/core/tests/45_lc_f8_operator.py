"""F8 · nothing refuses the operator's own erase (lifecycle-as-built § 3 F8).
Erase refuses only "all" (13:24); the erase door checks only that a person erases themselves (doors.py:96). 13:47 would delete
the operator's change on "all", and the erase set takes every unfiled node only the operator may change, each person's
identity:<p> and node-budget:<p> included (signin.py:916, :937). The operator id would keep naming the tombstone (25:7-13).
I3 requires: an operator remains. Expected to FAIL today: the erase is accepted."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f8")
U = person(w, 2, "an ordinary person")
og = w.run(op, "SELECT id::text FROM core_node_key('operator:group', %s)", (J({"kind": "Group", "name": "Operator"}),))[0][0]
w.link(op, og, og, SEE)
idn = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("identity:" + U, J({"kind": "PersonIdentity", "of": U})))[0][0]
bud = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("node-budget:" + U, J({"kind": "Budget", "of": U})))[0][0]
w.link(op, U, idn, SEE); w.link(op, U, bud, SEE)
nodes0 = w.one("SELECT count(*) FROM node")

st, rc = erase(w, op)
opnow = w.one("SELECT core_operator()::text")
C.add("F8: the operator's own erase is refused", st == "refused", num("refused", "%s: %s" % (st, rc)))
C.add("F8: an operator remains: core_operator() names a person who is not erased (I3)", not erased(w, opnow),
      num("a live operator", "core_operator() = %s, erased: %s" % (opnow, erased(w, opnow))))
gone = [k for k, n in (("operator:group", og), ("identity:U", idn), ("node-budget:U", bud)) if not w.one("SELECT count(*) FROM node WHERE id = %s", (n,))]
allc = w.one("SELECT count(*) FROM link WHERE dst = %s AND kind = 3 AND until IS NULL", (ALL,))
C.add("F8: the operator's group and the system's records about other people survive (I3)", gone == [], num("0 removed", "removed: %s" % gone))
C.add("F8: «all» keeps a lasting change link", allc > 0, num(">= 1", allc))
numbers.update(erase=st, nodes_before=nodes0, nodes_after=w.one("SELECT count(*) FROM node"), removed=gone, all_change_links=allc)

finish("45_lc_f8_operator", C, "F8: nothing refuses the operator's own erase", numbers, "one fresh database on the stand; acts as core_app")
