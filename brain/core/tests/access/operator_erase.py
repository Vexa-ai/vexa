"""The operator cannot erase themselves.
core_erase_self refuses a caller who is core_operator() (core/sql/records/erase.sql), so "all" keeps a live operator. Here the operator tries,
with the operator's group and records about another person in place: an operator must remain, and those records must survive."""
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
C.add("the operator's own erase is refused", st == "refused", num("refused", "%s: %s" % (st, rc)))
C.add("an operator remains: core_operator() names a person who is not erased", not erased(w, opnow),
      num("a live operator", "core_operator() = %s, erased: %s" % (opnow, erased(w, opnow))))
gone = [k for k, n in (("operator:group", og), ("identity:U", idn), ("node-budget:U", bud)) if not w.one("SELECT count(*) FROM node WHERE id = %s", (n,))]
allc = w.one("SELECT count(*) FROM link WHERE dst = %s AND kind = 3 AND until IS NULL", (ALL,))
C.add("the operator's group and the system's records about other people survive", gone == [], num("0 removed", "removed: %s" % gone))
C.add("\"all\" keeps a lasting change link", allc > 0, num(">= 1", allc))
numbers.update(erase=st, nodes_before=nodes0, nodes_after=w.one("SELECT count(*) FROM node"), removed=gone, all_change_links=allc)

finish("operator_erase", C, "the operator's own erase is refused", numbers, "one fresh database on the stand; acts as core_app")
