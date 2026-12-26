"""What every account gets is given once, and only on what a declaration made. The operator applies a declaration that gives groups rights on a
person's calendar and shelf. A right that was given and then ended, at sign-in, by a pass or by hand, is not given again by a later pass.
A record the person made at a declared key gets no right and is filed nowhere. A right declared for the first time still reaches what
sign-in made."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_once")
P = person(w, 2, "a person"); S = person(w, 5, "a third person"); Q = person(w, 3, "another person"); M = person(w, 4, "a member of the team")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, DESK, LATE = map(seed, ("team", "desk", "late"))
w.join(op, M, TEAM)
SHARED = w.run(op, "SELECT id::text FROM core_node_space_key(%s, 'shared', %s)", (TEAM, J({"kind": "Collection", "name": "shared"})))[0][0]
RIGHTS = [{"group": TEAM, "kind": "change"}, {"group": DESK, "kind": "see"}]
s = new(w, op, {"kind": "Setup", "name": "start", "version": 1, "holds": [TEAM, DESK]})
w.link(op, new(w, op, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": "account.new:calendar",
                       "value": {"body": {"kind": "Collection"}, "rights": RIGHTS, "in": [SHARED]}}), s, IN)
r = w.act(op, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (ALL, s)); C.add("the declaration is in force", r == "done", r)

def account(who):
    g = w.run(who, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + who, J({"kind": "Group", "name": "Account"})))[0][0]
    w.link(who, who, g, MEMBER); return g
def signed_in(who, g, key, rights):
    """the node and its rights in one transaction, as sign-in writes them"""
    with As(w.app, who) as c:
        n = c.execute("SELECT id::text FROM core_node_space_key(%s, %s, %s)", (g, key, J({"kind": "Collection"}))).fetchone()[0]
        for grp, k in rights: c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (grp, n, k))
    return n
def by_hand(who, g, key): return w.run(who, "SELECT id::text FROM core_node_space_key(%s, %s, %s)", (g, key, J({"kind": "Collection", "name": "mine"})))[0][0]
apply_ = lambda who, key, *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (who, J([{"key": key, "rights": [{"group": g, "kind": k} for g, k in rights]}])))[0][0]
has = lambda g, n, k: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = %s", (g, n, k)) == 1
file_ = lambda who: w.run(op, "SELECT core_account_in(%s, 'calendar', %s)", (who, SHARED))[0][0]
filed = lambda n: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 5", (n, SHARED)) == 1
DECLARED = ((TEAM, "change"), (DESK, "see"))

gP, gQ = account(P), account(Q)
E = signed_in(P, gP, "calendar", [(TEAM, CHANGE), (DESK, SEE)])
C.add("sign-in gave both rights: a pass adds nothing", apply_(P, "calendar", *DECLARED) == 0 and has(TEAM, E, CHANGE) and has(DESK, E, SEE))
w.unlink(P, TEAM, E, CHANGE)
C.add("a right of sign-in the person ended is not given again", apply_(P, "calendar", *DECLARED) == 0 and not has(TEAM, E, CHANGE) and not w.may(M, E, CHANGE))
C.add("the other right stays", has(DESK, E, SEE))
C.add("a right declared for the first time is added", apply_(P, "calendar", *DECLARED, (LATE, "see")) == 1 and has(LATE, E, SEE))
w.unlink(P, LATE, E, SEE)
C.add("a right a pass gave and the person ended is not given again", apply_(P, "calendar", *DECLARED, (LATE, "see")) == 0 and not has(LATE, E, SEE))
C.add("ended as change, declared as see: another right, so it is added", apply_(P, "calendar", (TEAM, "see")) == 1 and has(TEAM, E, SEE) and not has(TEAM, E, CHANGE))
w.link(P, TEAM, E, CHANGE)
C.add("the person gives it again by hand", has(TEAM, E, CHANGE) and apply_(P, "calendar", *DECLARED) == 0)
w.unlink(P, TEAM, E, CHANGE)
C.add("and ends it again: it stays ended", apply_(P, "calendar", *DECLARED) == 0 and not has(TEAM, E, CHANGE))
C.add("what sign-in made is filed as declared", file_(P) == "filed" and filed(E))

MINE = by_hand(Q, gQ, "calendar")
n = apply_(Q, "calendar", *DECLARED)
C.add("a record the person made at the declared key gets no right", n == 0 and not has(TEAM, MINE, CHANGE) and not has(DESK, MINE, SEE) and not w.may(M, MINE), n)
r = file_(Q); C.add("nor is it filed in the declared collection", r == "not the account's node" and not filed(MINE), r)
w.link(Q, DESK, MINE, SEE)
C.add("a right given on it by hand later makes it no declared record", apply_(Q, "calendar", *DECLARED) == 0 and not has(TEAM, MINE, CHANGE) and has(DESK, MINE, SEE))
OWN = group(w, Q, "Q's own"); B = signed_in(Q, gQ, "shelf", [(OWN, SEE)])
C.add("nor does a right for a group of the person's own, given as it was made", apply_(Q, "shelf", *DECLARED) == 0 and not has(TEAM, B, CHANGE))
gS = account(S)
with As(w.app, S) as c:                                                         # filed by the write that makes it, with no right on it yet
    F = c.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (gS, J({"kind": "Collection"}))).fetchone()[0]
    r = c.execute("SELECT core_account_in(%s, 'calendar', %s)", (S, SHARED)).fetchone()[0]
C.add("a node with no right on it is filed by the write that makes it", r == "filed" and filed(F), r)
C.add("and its filing says a declaration made it: a declared right reaches it", apply_(S, "calendar", *DECLARED) == 2 and has(TEAM, F, CHANGE), w.rows("SELECT src, kind FROM link WHERE dst = %s", (F,)))
for f in ("core_account_made(%s, %s)", "core_right_ended(%s, %s, 3::smallint)"):
    r = w.act(P, "SELECT " + f, (P, E)); C.add("the application does not ask %s itself" % f.split("(")[0], "permission denied" in r, r)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("account_rights_once", C, "a declared right is given once, and only on a record a declaration made", numbers,
       "one fresh database; the pass as the operator, everything else as the person, through core_app")
