"""The write rules: can the application role, with plain SQL, break one? Ported from A6 (every refusal and every positive case),
its extension (who may add and end a link) and A16 (both ends on two kinds, collection depth), on the promoted schema.
What changed against the spikes, because the walls are on here: where a caller may not even see the row it attacks, the write
touches 0 rows instead of raising. Both count as refused; each check says which happened. A6's cost comparison is not ported."""
import time
import psycopg
from lib import *

w = World("core_rules"); su = w.su; app = w.app; C = Checks()
run, one = w.run, w.one
def ref(name, caller, sql, expect, params=None, **kw):
    """must raise, with `expect` in the message"""
    C.refused(name, lambda: run(caller, sql, params, **kw), expect)
def no(name, caller, sql, params=None, expect=None):
    """must raise (with `expect` in the message if given) or touch 0 rows"""
    r = w.act(caller, sql, params)
    C.add(name, r == "no row" or (r.startswith("refused") and (expect is None or expect in r)), r)
def yes(name, caller, sql, params=None, n=1):
    try: got = run(caller, sql, params)
    except psycopg.Error as e: got = "refused: " + str(e).split("\n")[0]
    C.add(name, got == n, got)
NODE = "INSERT INTO node (id, body) VALUES (%s, %s)"
LINK = "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s)"
UNLINK = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s"
I = fid

# ---------- setup: "all" creates itself, then two people who create themselves, through the application role
w.mk(ALL, NODE, (ALL, "all")); A = w.person(2, "person A"); B = w.person(3, "person B")

# ---------- creating a node
with As(app, A) as x:     # step 12: the id is minted by the core (core_app may not name one); kept under the test's name I(10) for later rules
    N10 = str(x.execute("SELECT core_node_new(%s)", ("page",)).fetchone()[0])
    inside = x.execute("SELECT src::text, by::text, until FROM link WHERE dst = %s AND kind = 3", (N10,)).fetchall()
C.add("create: the node has a change link from its creator before the transaction ends", inside == [(A, A, None)], inside)
C.add("create: by is the caller, rev is 1", su.execute("SELECT by::text, rev FROM node WHERE id = %s", (N10,)).fetchone() == (A, 1))
w.mk(A, NODE, (I(10), "page"))   # the node later rules name I(10) (setup at a test-chosen id, owner path)
def create_then_delete():
    with As(app, A) as x:
        n = x.execute("SELECT core_node_new('rule3-gone')").fetchone()[0]; x.execute("DELETE FROM link WHERE dst = %s AND kind = 3", (n,))
C.refused("create, then delete its change link, same transaction", create_then_delete, "no change link")
C.add("...and that transaction left no node behind", one("SELECT count(*) FROM node WHERE body = 'rule3-gone'") == 0)
ref("create by a caller that is not a node", I(999999), "INSERT INTO node (body) VALUES (%s)", "foreign key", ("x",))
run(A, "INSERT INTO node (body) VALUES ('no id given')")
C.add("create with no id: the core makes a time-ordered id (version 7, this millisecond)",
      (lambda r: r[0][14] == "7" and abs(int(r[0].replace("-", "")[:12], 16) / 1000 - time.time()) < 5)(su.execute("SELECT id::text FROM node WHERE body = 'no id given'").fetchone()))

# ---------- rule 1: stale edit
E = "UPDATE node SET body = %s, rev = %s WHERE id = %s"
ref("1 stale edit (expects rev 2, current 1)", A, E, "stale edit", ("v", 3, I(10)))
ref("1 edit that states no revision", A, "UPDATE node SET body = 'v' WHERE id = %s", "stale edit", (I(10),))
ref("1 edit that goes backwards (rev = 0)", A, E, "stale edit", ("v", 0, I(10)))
no("1 an editor with no right to change the node (0 rows: the wall hides it)", B, E, ("v2", 2, I(10)))
run(A, LINK, (B, I(10), CHANGE))
C.add("1 correct edit by a second editor succeeds, rev +1 exactly, by = the editor", run(B, E, ("v2", 2, I(10))) == 1 and
      su.execute("SELECT rev, by::text, body FROM node WHERE id = %s", (I(10),)).fetchone() == (2, B, "v2"))
ref("1 the same edit again (now stale)", A, E, "stale edit", ("v2b", 2, I(10)))
waited, r = w.blocked_then((A, E, ("first", 3, I(10))), (B, E, ("second", 3, I(10))))
C.add("1 two editors, same expected revision: the second waits, then is refused", waited and "stale edit" in r and one("SELECT body FROM node WHERE id = %s", (I(10),)) == "first", "waited=%s second=%s" % (waited, r))
wins = bad = 0
for i in range(50):
    cur = one("SELECT rev FROM node WHERE id = %s", (I(10),))
    out = w.race([(A, E, ("a%d" % i, cur + 1, I(10))), (B, E, ("b%d" % i, cur + 1, I(10)))])
    wins += out.count("ok"); bad += sum(1 for o in out if o != "ok" and "stale edit" not in o)
C.add("1 50 races of two editors: exactly one wins each time", wins == 50 and bad == 0 and one("SELECT rev FROM node WHERE id = %s", (I(10),)) == 53, "winners %d of 100 attempts, other outcomes %d" % (wins, bad))
ref("1 a node's id cannot change (the column is not granted)", A, "UPDATE node SET id = %s, rev = rev + 1 WHERE id = %s", "permission denied", (I(14), I(10)))

# ---------- rule 2: cycles, per kind
for i in list(range(20, 32)) + list(range(920, 932)): w.mk(A, NODE, (I(i), "g"))
for k, nm, o in ((MEMBER, "member", 0), (IN, "in", 900)):   # separate nodes per kind: a group is never filed in a collection (R5)
    I_ = I; I = (lambda n, o=o, I_=I_: I_(n + o if 20 <= n <= 31 else n))
    ref("2 %s cycle: self" % nm, A, LINK, nm + " cycle", (I(20), I(20), k))
    yes("2 positive: a %s link is accepted" % nm, A, LINK, (I(20), I(21), k))
    ref("2 %s cycle: 2-step" % nm, A, LINK, nm + " cycle", (I(21), I(20), k))
    for i in range(21, 30): run(A, LINK, (I(i), I(i + 1), k))
    ref("2 %s cycle: long (10 steps)" % nm, A, LINK, nm + " cycle", (I(30), I(20), k))
    ref("2 %s cycle closed in one multi-row statement" % nm, A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s), (%s, %s, %s)", nm + " cycle", (I(30), I(31), k, I(31), I(25), k))
    ref("2 a %s link into «all»" % nm, A, LINK, "implicit", (I(20), ALL, k))
    I = I_
ref("2 changing a link's end in place", A, "UPDATE link SET until = NULL, dst = %s WHERE src = %s AND kind = 1", "permission denied", (I(22), I(20)))
wins = bad = 0
for i in range(30):
    a, b = I(200 + 2 * i), I(201 + 2 * i)
    w.mk(A, "INSERT INTO node (id, body) VALUES (%s, 'g'), (%s, 'g')", (a, b))
    out = w.race([(A, LINK, (a, b, MEMBER if i % 2 else IN)), (A, LINK, (b, a, MEMBER if i % 2 else IN))])
    wins += out.count("ok"); bad += sum(1 for o in out if o != "ok" and "cycle" not in o)
C.add("2 30 races closing a 2-cycle from both sides (15 per kind): exactly one wins each time", wins == 30 and bad == 0, "winners %d of 60, other outcomes %d" % (wins, bad))
C.add("2 no cycle of one kind exists in the links", one("""WITH RECURSIVE up(kind, node, anc) AS (SELECT kind, src, dst FROM link WHERE kind IN (1, 5)
      UNION SELECT up.kind, up.node, l.dst FROM up JOIN link l ON l.kind = up.kind AND l.src = up.anc) SELECT count(*) FROM up WHERE node = anc""") == 0)
ref("2 a member link in a repeatable-read transaction", A, LINK, "read committed only", (I(31), I(30), MEMBER), iso="REPEATABLE READ")
ref("2 a member link in a serializable transaction", A, LINK, "read committed only", (I(31), I(30), MEMBER), iso="SERIALIZABLE")

# ---------- rule 3: the last change link (node 11: created by A, nobody else holds anything)
X = I(11); w.mk(A, NODE, (X, "page for rule 3"))
DX = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3"
UX = "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = 3"
DAY = "2099-01-01T00:00:00+00"
ref("3 remove the only change link", A, DX, "no change link", (A, X))
ref("3 let the only change link lapse (set an end time)", A, UX, "no change link", (DAY, A, X))
yes("3 positive: a second change link is added", A, LINK, (B, X, CHANGE))
# (which message comes depends on the order the rows are met: once A's own link is gone inside the statement, A may no longer end B's)
ref("3 remove both change links in one statement", A, "DELETE FROM link WHERE dst = %s AND kind = 3", None, (X,))
C.add("3 ...both are still there", one("SELECT count(*) FROM link WHERE dst = %s AND kind = 3", (X,)) == 2)
yes("3 positive: one of two change links is removed (the holder gives up its own)", B, DX, (B, X))
ref("3 remove the one that is left", A, DX, "no change link", (A, X))
yes("3 positive: a change link with an end time is added (by the creator, S6)", A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, %s)", (B, X, DAY))
ref("3 remove the last one with no end time while an expiring one exists", A, DX, "no change link", (A, X))
ref("3 give the last one with no end time an end time while an expiring one exists", A, UX, "no change link", (DAY, A, X))
C.add("3 positive: the expiring one is made permanent, then the other gets an end time", run(A, UX, (None, B, X)) == 1 and run(A, UX, (DAY, A, X)) == 1)
ref("3 remove the last one, in a repeatable-read transaction", A, DX, "read committed only", (A, X), iso="REPEATABLE READ")
X2 = I(40); w.mk(A, NODE, (X2, "p")); run(A, LINK, (B, X2, CHANGE))
waited, r = w.blocked_then((A, DX, (A, X2)), (B, DX, (B, X2)))
C.add("3 two transactions each remove one of the last two: the second waits, then is refused", waited and "no change link" in r, "waited=%s second=%s" % (waited, r))
wins = bad = 0
for i in range(30):
    n = I(300 + i); w.mk(A, NODE, (n, "p")); run(A, LINK, (B, n, CHANGE))
    out = w.race([(A, DX, (A, n)), (B, DX, (B, n)) if i % 2 == 0 else (B, UX, ("now", B, n))])
    wins += out.count("ok"); bad += sum(1 for o in out if o != "ok" and "no change link" not in o)
C.add("3 30 races removing (or lapsing) the last two: exactly one wins each time", wins == 30 and bad == 0, "winners %d of 60, other outcomes %d" % (wins, bad))

# ---------- rule 4: no end time on a member or in link
for k, nm, o in ((MEMBER, "member", 0), (IN, "in", 900)):   # the nodes of rule 2's pass for that kind (R5)
    ref("4 insert a %s link with an end time" % nm, A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, %s, now() + interval '1 day')", None, (I(31 + o), I(30 + o), k))
    no("4 give an existing %s link an end time" % nm, A, "UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = %s", (I(20 + o), I(21 + o), k))
    C.add("4 ...the %s link has no end time" % nm, one("SELECT until IS NULL FROM link WHERE src = %s AND dst = %s AND kind = %s", (I(20 + o), I(21 + o), k)))
def owner_until():
    with su.transaction():
        su.execute("SELECT set_config('core.caller', %s, true)", (A,)); su.execute("UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = 1", (I(20), I(21)))
C.refused("4 the owner gives a member link an end time: refused by the constraint", owner_until, "check constraint")
yes("4 positive: a see link with an end time is accepted", A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 day')", (B, I(20)))

# ---------- rule 5: facts are append-only
C.add("5 positive: a fact is appended, by = the caller", [(r[0],) for r in run(A, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"t\": 1}', 'test') RETURNING by::text", (I(10),))] == [(A,)])
ref("5 UPDATE a fact (application role)", A, "UPDATE fact SET body = '{}' WHERE node = %s", "permission denied", (I(10),))
ref("5 DELETE a fact (application role)", A, "DELETE FROM fact WHERE node = %s", "permission denied", (I(10),))
ref("5 TRUNCATE fact (application role)", A, "TRUNCATE fact", "permission denied")
C.refused("5 UPDATE a fact (the owner)", lambda: su.execute("UPDATE fact SET body = '{}'"), "append-only")
C.refused("5 DELETE a fact (the owner)", lambda: su.execute("DELETE FROM fact"), "append-only")
C.refused("5 TRUNCATE fact (the owner)", lambda: su.execute("TRUNCATE fact"), "append-only")
C.add("5 the fact is still there", one("SELECT count(*) FROM fact WHERE node = %s AND source = 'test'", (I(10),)) == 1)

# ---------- rule 6: who, when and revision cannot be supplied; no write without a caller
n10, n20, n50 = "'%s'" % I(10), "'%s'" % I(20), "'%s'" % I(50); qa, qb = "'%s'" % A, "'%s'" % B
for name, sql in [
    ("node insert with by", "INSERT INTO node (id, body, by) VALUES (%s, 'x', %s)" % (n50, qb)),
    ("node insert with at", "INSERT INTO node (id, body, at) VALUES (%s, 'x', '2020-01-01')" % n50),
    ("node insert with rev", "INSERT INTO node (id, body, rev) VALUES (%s, 'x', 7)" % n50),
    ("node update of by", "UPDATE node SET by = %s, rev = rev + 1 WHERE id = %s" % (qb, n10)),
    ("node update of at", "UPDATE node SET at = '2020-01-01', rev = rev + 1 WHERE id = %s" % n10),
    ("node delete", "DELETE FROM node WHERE id = %s" % n10),
    ("link insert with by", "INSERT INTO link (src, dst, kind, by) VALUES (%s, %s, 2, %s)" % (qa, n20, qb)),
    ("link insert with at", "INSERT INTO link (src, dst, kind, at) VALUES (%s, %s, 2, '2020-01-01')" % (qa, n20)),
    ("link update of by", "UPDATE link SET by = %s WHERE dst = %s" % (qb, n10)),
    ("fact insert with by", "INSERT INTO fact (node, body, source, by) VALUES (%s, '{}', 't', %s)" % (n10, qb)),
    ("fact insert with at", "INSERT INTO fact (node, body, source, at) VALUES (%s, '{}', 't', '2020-01-01')" % n10),
    ("fact insert with id", "INSERT INTO fact (node, id, body, source) VALUES (%s, 1, '{}', 't')" % n10),
    ("closure insert", "INSERT INTO closure VALUES (%s, 1, %s, 1)" % (qa, qb)),
    ("truncate link", "TRUNCATE link"), ("truncate node", "TRUNCATE node CASCADE")]:
    ref("6 " + name, A, sql, "permission denied")
before = su.execute("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT rev FROM node WHERE id = %s)", (I(10),)).fetchone()
for name, sql, raises in [
    ("node insert", "INSERT INTO node (body) VALUES ('x')", True),
    ("node update", "UPDATE node SET body = 'x', rev = rev + 1 WHERE id = %s" % n10, False),      # no caller: the wall shows no row
    ("link insert", "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)" % (qa, n20), True),
    ("link update", "UPDATE link SET until = NULL WHERE src = %s AND dst = %s AND kind = 2" % (qb, n20), True),
    ("link delete", "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2" % (qb, n20), True),
    ("fact insert", "INSERT INTO fact (node, body, source) VALUES (%s, '{}', 't')" % n10, True)]:
    for label, caller in (("no caller set", None), ("empty caller", "")):
        if raises: ref("6 %s: %s" % (label, name), caller, sql, "no caller set")
        else: no("6 %s: %s (0 rows or refused)" % (label, name), caller, sql)
C.add("6 ...none of those writes changed anything", before == su.execute("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT rev FROM node WHERE id = %s)", (I(10),)).fetchone())
ref("6 a caller that is not an id", "abc", "INSERT INTO fact (node, body, source) VALUES (%s, '{}', 't')" % n10, "invalid input syntax")
C.refused("6 switch triggers off for the session", lambda: app.execute("SET session_replication_role = replica"), "permission denied")
C.refused("6 disable a trigger", lambda: app.execute("ALTER TABLE link DISABLE TRIGGER link_last_change"), "must be owner")
C.refused("6 replace the caller function", lambda: app.execute("CREATE OR REPLACE FUNCTION core_caller() RETURNS uuid LANGUAGE sql AS $$ SELECT '%s'::uuid $$" % B), None)
C.refused("6 make a function of its own in the core's schema", lambda: app.execute("CREATE FUNCTION public.mine() RETURNS int LANGUAGE sql AS 'SELECT 1'"), "permission denied")
C.refused("6 drop the by default", lambda: app.execute("ALTER TABLE fact ALTER COLUMN by SET DEFAULT NULL"), "must be owner")
C.refused("6 become the owner", lambda: app.execute("SET ROLE core_owner"), "permission denied")
C.add("6 positive, stated: a blind bump 'rev = rev + 1' passes the revision rule (the database cannot tell it from a stated revision)",
      run(A, "UPDATE node SET body = 'blind', rev = rev + 1 WHERE id = %s", (I(10),)) == 1, "the API must always send the number it read")
ref("6 a fact by a caller that is not a node (A6's gap, closed by the foreign key on by)", I(888888), "INSERT INTO fact (node, body, source) VALUES (%s, '{}', 't')" % n10, None)

# ---------- rule 7 (A6's extension): who may add and who may end a link.  A, B, Cc people; G a group, P a page (A's); H a group (B's)
Cc = w.person(4, "person C"); G, P, H = I(100), I(101), I(102)
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, 'group G'), (%s, 'page P')", (G, P))
yes("7 creating nodes still works (each first change link is added by the database)", A, "INSERT INTO node (body) VALUES ('g2'), ('p2')", None, 2)
w.mk(B, NODE, (H, "group H"))
ref("7 a first-change-link claim on an existing node", B, LINK, None, (B, P, CHANGE))
ref("7 member: the writer may change only the group (A puts B in A's group)", A, LINK, "may not", (B, G, MEMBER))
ref("7 member: the writer may change only the member (B puts itself in A's group)", B, LINK, "may not", (B, G, MEMBER))
yes("7 grant: A gives B change on the group", A, LINK, (B, G, CHANGE))
yes("7 member: accepted when the writer may change both ends (B joins)", B, LINK, (B, G, MEMBER))
ref("7 in: the writer may change only the page (A files its page in B's group H)", A, LINK, "may not", (P, H, IN))
ref("7 in: the writer may change only the collection (B files A's page in H)", B, LINK, "may not", (P, H, IN))
yes("7 in: accepted, A puts its own page in its own collection", A, LINK, (P, G, IN))
yes("7 A takes B's change on the group back", A, UNLINK, (B, G, CHANGE))
no("7 end member: a third party", Cc, UNLINK, (B, G, MEMBER))
no("7 end member: by giving it an end time", A, "UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = 1", (B, G))
yes("7 end member: the member leaves alone (may change only itself)", B, UNLINK, (B, G, MEMBER))
w.join(A, B, G)
yes("7 end member: the group removes the member alone (may change only the group)", A, UNLINK, (B, G, MEMBER))
ref("7 grant: to oneself on someone else's node", B, LINK, None, (B, P, SEE))
yes("7 grant: the owner gives C see on the page", A, LINK, (Cc, P, SEE))
ref("7 grant: the holder of see passes it on", Cc, LINK, None, (B, P, SEE))
no("7 end grant: a third party", B, UNLINK, (Cc, P, SEE))
no("7 end grant: a third party, by an end time", B, "UPDATE link SET until = now() WHERE src = %s AND dst = %s AND kind = 2", (Cc, P))
yes("7 end grant: the holder gives up its own", Cc, UNLINK, (Cc, P, SEE))
yes("7 grant again, with an end time", A, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '2 days')", (Cc, P))
U2 = "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = 2"
ref("7 the holder makes its own grant last longer", Cc, U2, "may not", ("2099-01-01T00:00:00+00", Cc, P))
ref("7 the holder makes its own grant permanent", Cc, U2, "may not", (None, Cc, P))
yes("7 the holder shortens its own grant", Cc, "UPDATE link SET until = now() + interval '1 day' WHERE src = %s AND dst = %s AND kind = 2", (Cc, P))
yes("7 end grant: whoever may change the target", A, UNLINK, (Cc, P, SEE))
yes("7 A takes its page out of its collection (else A keeps change on the page through the collection)", A, UNLINK, (P, G, IN))
ref("7 end grant: the holder gives up the node's last lasting change", A, UNLINK, "no change link", (A, P, CHANGE))
yes("7 a second change holder", A, LINK, (Cc, P, CHANGE))
yes("7 end grant: a holder gives up its change when another remains", Cc, UNLINK, (Cc, P, CHANGE))
ref("7 ...and now has no say on the node", Cc, LINK, None, (Cc, P, CHANGE))
yes("7 the creator grants C change again", A, LINK, (Cc, P, CHANGE))
yes("7 C may grant change onward (S6 as narrowed: any holder of change grants)", Cc, LINK, (B, P, CHANGE))
yes("7 ...and A ends the grant C wrote (not written by the creator: any holder of change)", A, UNLINK, (B, P, CHANGE))
yes("7 S6: the creator ends another holder's change link (A removes C)", A, UNLINK, (Cc, P, CHANGE))
yes("7 ...and the creator's own change can be ended by another holder: B is given change on G, B removes A (the creator)", A, LINK, (B, G, CHANGE))
no("7 ...B ends the creator's change on G: refused since step 15 (R6, the creator's change is only the creator's to end)", B, UNLINK, (A, G, CHANGE))
yes("7 ...the creator still has its say on G", A, "UPDATE node SET body = 'x', rev = rev + 1 WHERE id = %s", (G,))
# through a group: a group that holds change on itself makes every member its admin (why the model says a group never does)
yes("7 C lets B change C's person node", Cc, LINK, (B, Cc, CHANGE))
no("7 ...B cannot put C in H: joining a person is theirs since step 15 (D4)", B, LINK, (Cc, H, MEMBER))
no("7 ...H cannot be given change on H since step 15 (a holder nobody can act as, F11)", B, LINK, (H, H, CHANGE))
yes("7 ...A gives H see on the page", A, LINK, (H, P, SEE))
no("7 a member cannot give up a grant held by its group (the holder is the group)", Cc, UNLINK, (H, P, SEE))
no("7 no member acts through a group's change on itself any more (C was never let in by B)", Cc, UNLINK, (Cc, H, MEMBER))
yes("7 plain link out of one's own node, to a node one may see", A, LINK, (P, I(10), 100))
ref("7 plain link out of someone else's node", B, LINK, None, (P, H, 100))
no("7 end plain: not whoever may change the source", B, "DELETE FROM link WHERE src = %s AND kind = 100", (P,))
yes("7 end plain: whoever may change the source", A, "DELETE FROM link WHERE src = %s AND kind = 100", (P,))

# ---------- collection depth (A16): a setting that applies to `in` only
su.execute("UPDATE core_setting SET val = 3 WHERE key = 'in_depth'")
D = [I(500 + i) for i in range(12)]
for n in D: w.mk(A, NODE, (n, "depth test"))
dsteps = [w.act(A, LINK, (D[i], D[i + 1], IN)) for i in range(4)]            # doc in c1 in c2 in c3, then c3 in c4
msteps = [w.act(A, LINK, (D[i], D[i + 1], MEMBER)) for i in range(5, 11)]    # six member levels
su.execute("UPDATE core_setting SET val = NULL WHERE key = 'in_depth'")
C.add("depth setting 3: three `in` levels accepted, the fourth refused; six member levels accepted",
      dsteps[:3] == ["done"] * 3 and "nest at most 3" in dsteps[3] and msteps == ["done"] * 6, "in: %s · member: %s" % (dsteps, msteps))

# ---------- end state
orphans = unruly(su)
C.add("end: no node without a lasting change link", orphans == 0, "%d of %d nodes" % (orphans, one("SELECT count(*) FROM node")))
C.add("end: closure has 0 differences", one("SELECT core_closure_check()") == 0)
refused = sum(1 for r in C.rows if r["detail"].startswith("refused") or r["detail"] == "no row")
finish("02_rules", C, "write rules: %d refusals and %d positive cases, %s" % (refused, len(C.rows) - refused, "all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "every tested write is plain SQL by role core_app with the caller in the transaction setting core.caller; rules, record and walls all on; "
       "a handful of people, groups and pages; no cost measured (A6 measured the rules at 0.96 to 1.32 times bare tables, on bigint, without walls)")
