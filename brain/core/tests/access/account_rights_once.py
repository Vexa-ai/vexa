"""What every account gets is given once, and only on what a declaration made. The operator applies a declaration that gives groups rights on a
person's calendar and shelf. A right that was given and then ended, at sign-in, by a pass or by hand, is not given again by a later pass.
A record the person made at a declared key gets no right and is filed nowhere. A right declared for the first time still reaches what
sign-in made: by the mark sign-in leaves, whatever became of the filing, and, for a record from before the marks, by what the write that
made it also wrote, also when the operator who made the group has left."""
import datetime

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
        if key == "calendar": c.execute("SELECT core_account_mark(%s)", (key,))   # sign-in marks a node its declaration in force makes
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
    c.execute("SELECT core_account_mark('calendar')")                           # sign-in's mark, in the same write: the mark alone says a declaration made it
C.add("a node with no right on it is filed by the write that makes it", r == "filed" and filed(F), r)
C.add("and its mark says a declaration made it: a declared right reaches it", apply_(S, "calendar", *DECLARED) == 2 and has(TEAM, F, CHANGE), w.rows("SELECT src, kind FROM link WHERE dst = %s", (F,)))

# the mark: sign-in's write marks the record, and a filing or a right that did not come then comes with a later pass
T = person(w, 6, "a fourth person"); gT = account(T); marks = lambda n: w.one("SELECT count(*) FROM core_declared_node WHERE node = %s", (n,))
w.link(M, Q, SHARED, SEE)                                                      # a holder the declaration does not name: the filing is refused for now
with As(w.app, T) as c:
    N = c.execute("SELECT id::text FROM core_node_space_key(%s, 'calendar', %s)", (gT, J({"kind": "Collection"}))).fetchone()[0]
    c.execute("SELECT core_account_mark('calendar')")
    r = c.execute("SELECT core_account_in(%s, 'calendar', %s)", (T, SHARED)).fetchone()[0]
C.add("sign-in could not file the record: it stands, marked, with no right and no filing", r == "a holder outside the declared rights" and marks(N) == 1 and not filed(N) and not has(TEAM, N, CHANGE), r)
r = file_(T); C.add("a pass while the filing is refused: the same answer", r == "a holder outside the declared rights" and not filed(N), r)
w.unlink(M, Q, SHARED, SEE)
r = file_(T); C.add("the next pass files it", r == "filed" and filed(N), r)
C.add("and a right declared later reaches it", apply_(T, "calendar", (LATE, "see")) == 1 and has(LATE, N, SEE))
MARK = "SELECT core_account_mark(%s)"
for what, who, key in (("a record that was there before", Q, "calendar"), ("a key no declaration names", Q, "shelf"), ("no record at the key", op, "calendar")):
    r = w.act(who, MARK, (key,)); C.add("no mark: " + what, r.startswith("refused"), r)
C.add("the person's own record has no mark, and still gets no right", marks(MINE) == 0 and apply_(Q, "calendar", *DECLARED) == 0)
for q in ("SELECT * FROM core_declared_node", "INSERT INTO core_declared_node VALUES ('%s')" % MINE, "DELETE FROM core_declared_node"):
    r = w.act(Q, q); C.add("the application does not touch the marks: %s" % q.split(" ")[0], "permission denied" in r, r)

# a record from before the marks, whose group's maker was an operator then and is none now
OPG = w.run(op, "SELECT core_key_id('operator:group')::text")[0][0]; Z = person(w, 7, "an operator for a while"); V = person(w, 8, "a fifth person")
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
w.must(Z, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (Z, J({"consent": "member", "group": OPG, "until": until})))
w.run(op, "SELECT core_member_add(%s, %s)", (Z, OPG))
ZG = group(w, Z, "made by that operator"); gV = account(V)
O = signed_in(V, gV, "calendar", [(ZG, SEE)])
member = lambda: w.run(op, "SELECT core_operator_member(%s)", (Z,))[0][0]
was = member(); w.unlink(op, Z, OPG, MEMBER)
C.add("the maker of the group is an operator no more", was is True and member() is False)
C.add("a right declared later still reaches the record", marks(O) == 1 and apply_(V, "calendar", (ZG, "see"), (LATE, "see")) == 1 and has(LATE, O, SEE))
OTHERS = group(w, M, "made by no operator"); U = person(w, 9, "a sixth person"); gU = account(U); X = signed_in(U, gU, "calendar", [(OTHERS, SEE)])
C.add("the mark alone decides: a marked record takes a right declared later, whoever made its groups", apply_(U, "calendar", (LATE, "see")) == 1 and has(LATE, X, SEE))
for f in ("core_account_made(%s, %s)", "core_right_ended(%s, %s, 3::smallint)"):
    r = w.act(P, "SELECT " + f, (P, E)); C.add("the application does not ask %s itself" % f.split("(")[0], "permission denied" in r, r)
C.add("the record and the links agree", w.one("SELECT count(*) FROM link_replay_diff") == 0)

finish("account_rights_once", C, "a declared right is given once, and only on a record a declaration made", numbers,
       "one fresh database; the pass as the operator, everything else as the person, through core_app")
