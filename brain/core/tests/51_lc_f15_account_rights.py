"""F15 · the account-rights pass only adds (lifecycle-as-built § 3 F15).
core_account_rights(person, entries) (44-account-rights.sql) is how a revision of the operator's values.new_account reaches every
existing Person (connections.declared_pass). For each declared right missing on the Person's entry node it adds the link
(44:43-47); a right the revision no longer declares is never taken away ("only added, none taken away", 44:6-7).
Here the operator applies a declaration whose entry gives the team see on P's calendar node, then a revision without that right.
I1 requires the team's see to be gone after the second pass. Expected to FAIL today."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_lc_f15")
P = person(w, 2, "P")
TEAM = w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:lc-team", J({"kind": "Group", "name": "team"})))[0][0]   # a Group's seed node
G = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + P, J({"kind": "Group", "name": "Account"})))[0][0]  # signin.own_nodes
w.link(P, P, G, MEMBER)
E = w.run(P, "SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (G, J({"kind": "Calendar"})))[0][0]               # signin.account_nodes 1a

V1 = [{"key": "calendar", "rights": [{"group": "group:lc-team", "kind": "see"}]}]
V2 = [{"key": "calendar", "rights": []}]                                                   # the revision drops the team's see
a1 = w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (P, J(V1)))[0][0]
see = lambda: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 2", (TEAM, E))
C.add("setup: the first pass adds the declared right (1 link)", a1 == 1 and see() == 1, (a1, see()))
a2 = w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (P, J(V2)))[0][0]
left = see()
C.add("F15: a right the revision no longer declares is taken away from the existing account (I1)", left == 0,
      num("0 links", "%d link (the second pass changed %d)" % (left, a2)))
numbers.update(first_pass_added=a1, second_pass_changed=a2, undeclared_right_left=left)

finish("51_lc_f15_account_rights", C, "F15: the account-rights pass only adds", numbers, "one fresh database on the stand; acts as core_app, the pass as the operator")
