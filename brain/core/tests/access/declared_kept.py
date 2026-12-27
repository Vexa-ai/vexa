"""The settings of every account only add. A right the operator's declaration gave stays when a later pass no longer names it: the pass
counts it and takes nothing away, so a setup that ended or is missing ends nobody's right. The health report counts such rights that still
stand: against the declarations in force, not what a pass was told."""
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

# the health report's count: the calendar carries two rights a pass gave, team change and desk see, and one of sign-in, which is no mark
counted = lambda: dict(w.rows("SELECT name, faults FROM core_report.verify_report()")).get("core_declared_left_count")
def land(version, rights, more=()):
    """the setup `start` at this version: its account.new:calendar with these rights, and an account.right for each of more"""
    s = new(w, op, {"kind": "Setup", "name": "start", "version": version, "holds": sorted({g for g, _ in rights} | {g for g, _ in more})})
    decls = [("account.new:calendar", {"body": {"kind": "Calendar"}, "rights": [{"group": g, "kind": k} for g, k in rights]})]
    for k, v in decls + [("account.right:calendar:" + g, {"kind": kind}) for g, kind in more]:
        w.link(op, new(w, op, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": v}), s, IN)
    r = w.act(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, s))
    if r != "done": raise RuntimeError("landing version %s: %s" % (version, r))
    return s
C.add("no declaration is in force: both rights are counted", counted() == 2, counted())
land(1, [(DESK, "see")], [(TEAM, "change")])
C.add("both are named, one by a declaration of its own: none is counted", counted() == 0, counted())
BYKEY = "UPDATE landed_decl SET value = jsonb_set(value, '{rights,0,group}', to_jsonb(%s::text)) WHERE key = 'account.new:calendar'"
w.su.execute(BYKEY, ("group:desk",))                                            # as a brain from before a declaration named its groups by id
C.add("a declaration that names the group by its key names the same right: none is counted", counted() == 0, counted())
w.su.execute(BYKEY, ("group:other",)); C.add("another key names another group: the right is counted", counted() == 1, counted())
w.su.execute(BYKEY, (DESK,))
s2 = land(2, [(DESK, "see"), (TEAM, "see")])
C.add("the newer version names the team with another kind: its right to change is counted", counted() == 1, counted())
C.add("counting changes nothing", has(TEAM, CHANGE) and has(DESK, SEE))
w.unlink(P, TEAM, E, CHANGE)
C.add("a right that was ended is not counted", counted() == 0, counted())
w.link(P, TEAM, E, CHANGE)
C.add("nor is one the person then gave by hand", has(TEAM, CHANGE) and counted() == 0, counted())
w.run(op, "SELECT core_end(%s, 'person')", (s2,))
C.add("the setup is ended: the right it named is counted, and stays", counted() == 1 and has(DESK, SEE), counted())
r = w.act(P, "SELECT core_declared_left_count()"); C.add("the application does not ask for the count", "permission denied" in r, r)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("declared_kept", C, "a declared right stays when a later pass no longer names it", numbers,
       "one fresh database; the pass as the operator, everything else as the person, through core_app")
