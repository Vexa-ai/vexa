"""What every account gets only grows: a right a declaration gave to an account stays when a revision no longer names it, and is counted.
The operator applies a declaration that gives groups rights on a person's calendar, then a revision with fewer. What the first pass gave stays.
What the person gave by hand stays too, also when it is the same right given again, or one the declaration named after the person did."""
from lc import *

C = Checks(); numbers = {}
w, op = world("core_rights_less")
P = person(w, 2, "a person"); M = person(w, 3, "a member of the team"); Q = person(w, 4, "another person")
seed = lambda key: w.run(op, "SELECT id::text FROM core_node_key(%s, %s)", ("group:" + key, J({"kind": "Group", "name": key})))[0][0]
TEAM, DESK, OWN, AGAIN, BASE = map(seed, ("team", "desk", "own", "again", "base"))
w.join(op, M, TEAM)
def calendar(who):
    g = w.run(who, "SELECT id::text FROM core_node_key(%s, %s)", ("account-group:" + who, J({"kind": "Group", "name": "Account"})))[0][0]
    w.link(who, who, g, MEMBER)
    with As(w.app, who) as x:                                                    # as sign-in: the node and its rights in one transaction
        n = x.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (g, J({"kind": "Calendar"}))).fetchone()[0]
        x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)", (BASE, n, SEE))
    return n
E, EQ = calendar(P), calendar(Q)
apply_ = lambda who, *rights: w.run(op, "SELECT core_account_rights(%s, %s::jsonb)", (who, J([{"key": "calendar", "rights": [{"group": "group:" + g, "kind": k} for g, k in rights]}])))[0][0]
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

finish("account_rights_add", C, "a right a declaration gave stays when it is no longer declared, and is counted; what a person gave stays", numbers,
       "one fresh database; the pass as the operator, everything else as the person, through core_app")
