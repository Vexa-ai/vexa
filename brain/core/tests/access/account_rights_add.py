"""What every account gets only grows. A right a declaration gave to an account stays when a later pass no longer names it, and so does what
the person gave by hand, also the same right given again; a setup that ended or is missing ends nobody's right. The health report counts
the declared rights that still stand against the declarations in force, not against what a pass was told."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_less")
P = person(w, 2, "a person"); M = person(w, 3, "a member of the team"); Q = person(w, 4, "another person")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, DESK, OWN, AGAIN, BASE = map(seed, ("team", "desk", "own", "again", "base"))
ID = dict(team=TEAM, desk=DESK, own=OWN, again=AGAIN)          # a declared right names its Group by id
w.join(op, M, TEAM)
def calendar(who):
    g = w.run(who, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + who, J({"kind": "Group", "name": "Account"})))[0][0]
    w.link(who, who, g, MEMBER)
    with As(w.app, who) as x:                                                    # as sign-in: the node and its rights in one transaction
        n = x.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (g, J({"kind": "Calendar"}))).fetchone()[0]
        x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BASE, n, SEE))
    w.su.execute("INSERT INTO core_declared_node VALUES (%s)", (n,))   # the mark sign-in sets (core_account_mark): only such a node takes rights
    return n
E, EQ = calendar(P), calendar(Q)
apply_ = lambda who, *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (who, J([{"key": "calendar", "rights": [{"group": ID[g], "kind": k} for g, k in rights]}])))[0][0]
has = lambda g, k, n=E: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (g, n, k)) == 1

w.link(P, OWN, E, SEE)                                                        # by hand, before the declaration names it
n = apply_(P, ("team", "change"), ("desk", "see"), ("own", "see"), ("again", "see")); apply_(Q, ("team", "change"))
C.add("the first pass adds what is missing", n == 3 and has(TEAM, CHANGE) and has(DESK, SEE) and has(AGAIN, SEE), n)
C.add("a member of the team may change the calendar", w.may(M, E, CHANGE))
ends = lambda: w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'link.remove' AND by = %s", (E, P))
w.unlink(P, AGAIN, E, SEE); w.link(P, AGAIN, E, SEE)                          # ended and given again, by hand
was = ends()
C.add("an entry with a right that cannot be read changes nothing", apply_(P, ("desk", "member")) == 0 and has(TEAM, CHANGE))
n = apply_(P, ("desk", "see"))
C.add("a right the revision no longer names stays", n == 0 and has(TEAM, CHANGE) and w.may(M, E, CHANGE), n)
C.add("one it still names stays", has(DESK, SEE))
C.add("one the person gave stays, though the declaration named it for a while", has(OWN, SEE))
C.add("one the person gave again by hand stays", has(AGAIN, SEE))
C.add("another account is left alone until its own pass", has(TEAM, CHANGE, EQ))
C.add("nothing ends, so nothing of an end is on the record", ends() == was)
C.add("the same pass again changes nothing", apply_(P, ("desk", "see")) == 0)
C.add("named again, nothing is missing, and it still stays", (apply_(P, ("team", "change"), ("desk", "see")), apply_(P, ("desk", "see"))) == (0, 0) and has(TEAM, CHANGE))
C.add("see in place of change: see is given, change stays", (apply_(Q, ("team", "see")), has(TEAM, SEE, EQ), has(TEAM, CHANGE, EQ)) == (1, True, True))
C.add("the person's own right is untouched", w.may(P, E, CHANGE) and w.may(Q, EQ, CHANGE))
r = w.act(P, "SELECT * FROM core_declared_right"); C.add("the application does not read the marks", "permission denied" in r, r)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

# ---- the health report counts what stays and no declaration in force names
w, op = world("core_declared_kept")
P = person(w, 2, "a person"); M = person(w, 3, "a member of the team")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, DESK, BASE = map(seed, ("team", "desk", "base"))
ID = dict(team=TEAM, desk=DESK)
w.join(op, M, TEAM)
g = w.run(P, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + P, J({"kind": "Group", "name": "Account"})))[0][0]
w.link(P, P, g, MEMBER)
with As(w.app, P) as x:                                                        # as sign-in: the node and its rights in one transaction
    E = x.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (g, J({"kind": "Calendar"}))).fetchone()[0]
    x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BASE, E, SEE))
w.su.execute("INSERT INTO core_declared_node VALUES (%s)", (E,))   # the mark sign-in sets (core_account_mark): only such a node takes rights
apply_ = lambda *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (P, J([{"key": "calendar", "rights": [{"group": ID[g], "kind": k} for g, k in rights]}])))[0][0]
has = lambda g, k: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (g, E, k)) == 1

n = apply_(("team", "change"), ("desk", "see"))
n = apply_(("desk", "see"))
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
C.add("the record and the links agree, there too", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("account_rights_add", C, "what every account gets only grows: a right no longer declared stays, and the report counts it", numbers,
       "two fresh databases; the pass as the operator, everything else as the person, through core_app")
