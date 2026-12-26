"""The settings of every account only add. A right the operator's declaration gave stays when a later pass no longer names it: the pass
counts it and takes nothing away, so a setup that ended or is missing ends nobody's right."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_declared_kept")
P = person(w, 2, "a person"); M = person(w, 3, "a member of the team")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, DESK, BASE = map(seed, ("team", "desk", "base"))
w.join(op, M, TEAM)
g = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + P, J({"kind": "Group", "name": "Account"})))[0][0]
w.link(P, P, g, MEMBER)
with As(w.app, P) as x:                                                        # as sign-in: the node and its rights in one transaction
    E = x.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (g, J({"kind": "Calendar"}))).fetchone()[0]
    x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BASE, E, SEE))
apply_ = lambda *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (P, J([{"key": "calendar", "rights": [{"group": "group:" + g, "kind": k} for g, k in rights]}])))[0][0]
has = lambda g, k: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (g, E, k)) == 1

n = apply_(("team", "change"), ("desk", "see"))
C.add("the first pass adds what is missing", n == 2 and has(TEAM, CHANGE) and has(DESK, SEE), n)
n = apply_(("desk", "see"))
C.add("a pass that no longer names a right takes nothing away", n == 0 and has(TEAM, CHANGE) and w.may(M, E, CHANGE), n)
n = apply_()
C.add("a pass that names nothing takes nothing away", n == 0 and has(TEAM, CHANGE) and has(DESK, SEE), n)
C.add("the right is still marked as the declaration's", w.one("SELECT count(*) FROM core_declared_right WHERE node = %s", (E,)) == 2)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("declared_kept", C, "a declared right stays when a later pass no longer names it", numbers,
       "one fresh database; the pass as the operator, everything else as the person, through core_app")
