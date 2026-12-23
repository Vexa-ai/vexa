"""(core/sql/63-operator-group.sql, schema step 53): operator rights
belong to the operator's group, shared equally by its members. On a brain bootstrap.sql made (the admin its first member):
  1 bootstrap makes the admin a member of operator:group; a second person joins with their own consent, added by a member;
  2 any member removes another: the second removes the third, who then can neither land on "all", publish, nor write a loop cap,
    while the second lands a setup on "all" and publishes (the policy's "Two operators" check);
  3 the first operator's id stays a member while brain-api's seed paths act as it: not removed, not left, not erased or ended;
    a group inside the operator's group is the members' too: a holder of change on it brings no group of its own in, nor itself,
    and no group comes in holding a person who did not consent; an ended group on the path breaks membership (C16);
  4 an automation under a Grant: with core.cause set (the worker's step, run as the automation's identity) no caller holds operator
    rights, the Grant's person included: no loop cap, no landing on "all", no publishing, no new member of the operator's group;
  5 a member link is never ended by time nor moved, even by the core's own role (03-tables refuses both, 23514; the walls let
    core_app no kind-1 update; link_operator_last's update branch is a second guard behind that): a direct member next to an empty group is the last person, and a member link
    inside a group in the operator's group that holds the last person is not moved out either;
  6 production's shape (a second brain): the operator's group's one member is a group holding two people, the operator one of them; step
    53 adds nothing there (a nodata step); one of the two leaves, and the last is neither removed, moved out nor ended;
  7 an install of step 52 whose group holds no person: the founding id alone is the operator until a person is a member;
  8 (step 54) one statement that cuts two member links at once is judged on the walk before it: core_erase_self by the sole change
    holder of a group inside the operator's group, which holds the last person, is refused. Step 54 also: install names the first
    operator by address (1), and under an automation's cause core_declared counts no writer as the operator's (4).
Acts run as core_app with core.caller set (as brain-api sets it); inspections as the superuser."""
import json, datetime
import psycopg
from lib import *
import lib; lib.ELEVATE = True   # step 72: these members act stepped up (core.elevated naming them); 96_operator_role holds the unmarked side
from harness import psql

C = Checks(); J = json.dumps
DB = "core_operator_group"
su, app = fresh_db(DB); w = World(DB, su, app)
ADMIN = bootstrap(DB, "owner@opgroup.example")                                   # the first operator, named by address at install
G = w.run(ADMIN, "SELECT core_key_id('operator:group')::text")[0][0]


def code(caller, sql, p=None, cause=None):
    """'done' or the refusal's SQLSTATE; cause: core.cause on the transaction, as the worker sets it for a step"""
    try:
        with As(w.app, caller) as c:
            if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),))
            c.execute(sql, p)
        return "done"
    except psycopg.Error as e:
        return e.sqlstate


def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
LAND = "INSERT INTO link (src, dst, kind) VALUES ('%s', %%s, 110)" % ALL
PUBLISH = "INSERT INTO link (src, dst, kind) VALUES ('%s', %%s, 2)" % ALL
CAP = "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'operator')"


def member(x): return w.one("SELECT core_operator_member(%s)", (x,))


# ---- 1 -------------------------------------------------------------------------------------------------------------------------
C.add("1 bootstrap: the admin named at install is the operator's group's first member (a direct member link)",
      w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (ADMIN, G)) == 1 and member(ADMIN) is True)
C.add("1 install by address: the operator is a new id, the address its core setting operator_email",
      w.one("SELECT (SELECT id::text FROM core_operator_id), (SELECT value #>> '{}' FROM core_setting WHERE key = 'operator_email')") == ADMIN
      and w.one("SELECT value #>> '{}' FROM core_setting WHERE key = 'operator_email'") == "owner@opgroup.example")
try: bootstrap("core_operator_group", "again@opgroup.example"); r1 = "done"
except RuntimeError: r1 = "refused"
C.add("1 bootstrap a second time: refused (the first operator is named once)", r1 == "refused" and w.one("SELECT count(*) FROM core_operator_id") == 1)
DBB = "core_operator_group_bad"; suB, appB = fresh_db(DBB)
try: bootstrap(DBB, "not an address"); r1 = "done"
except (RuntimeError, AttributeError): r1 = "refused"
C.add("1 bootstrap with something that is not one address: refused, nothing written", r1 == "refused"
      and suB.execute("SELECT count(*) FROM node").fetchone()[0] == 0); suB.close(); appB.close()
M = w.person(9912, J({"kind": "Person", "name": "second"}))
X = w.person(9913, J({"kind": "Person", "name": "outsider"}))
C.add("1 a member adds a person without their consent: refused", code(ADMIN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (M, G)) == "42501")
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
w.must(M, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (M, J({"consent": "member", "group": G, "until": until})))
ADD = "SELECT core_member_add(%s, %s)"                                             # the API's door for a consent join (server.op_link)
C.add("1 an outsider adds the consenting person: refused (only a member adds)", code(X, ADD, (M, G)) == "42501")
C.add("1 a member adds the person who consented", code(ADMIN, ADD, (M, G)) == "done" and member(M) is True)

# ---- 2 -------------------------------------------------------------------------------------------------------------------------
DEL = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1"
Z = w.person(9916, J({"kind": "Person", "name": "third"}))
w.must(Z, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (Z, J({"consent": "member", "group": G, "until": until})))
C.add("2 a second member adds a third person who consented (members are equal)", code(M, ADD, (Z, G)) == "done" and member(Z) is True)
SZ = mk(Z, {"kind": "Setup", "name": "third-s", "version": 1})
C.add("2 the third member lands a setup on «all»", code(Z, LAND, (SZ,)) == "done")
C.add("2 a member removes another (any member removes any member)", code(M, DEL, (Z, G)) == "done" and member(Z) is False)
SZ2, NZ = mk(Z, {"kind": "Setup", "name": "third-s2", "version": 1}), mk(Z, {"kind": "Note"})
C.add("2 the former member no longer lands on «all»", code(Z, LAND, (SZ2,)) == "42501")
C.add("2 the former member no longer publishes", code(Z, PUBLISH, (NZ,)) == "42501")
C.add("2 the former member no longer writes a loop cap", code(Z, CAP, (NZ, J({"kind": "loop-cap", "limit": 5}))) == "42501")
SM, NM = mk(M, {"kind": "Setup", "name": "second-s", "version": 1}), mk(M, {"kind": "Note"})
C.add("2 the remaining member lands a setup on «all»", code(M, LAND, (SM,)) == "done")
C.add("2 the remaining member publishes", code(M, PUBLISH, (NM,)) == "done")
C.add("2 the remaining member writes a loop cap", code(M, CAP, (NM, J({"kind": "loop-cap", "limit": 5}))) == "done")
C.add("2 the remaining member vouches", code(M, "SELECT core_vouch(%s, 1)", (NM,)) == "done")

# ---- 3 -------------------------------------------------------------------------------------------------------------------------
C.add("3 the first operator's id is not removed by another member (the seed paths act as it)",
      code(M, DEL, (ADMIN, G)) == "42501" and member(ADMIN) is True)
C.add("3 the first operator's id does not leave", code(ADMIN, DEL, (ADMIN, G)) == "42501" and member(ADMIN) is True)
code(M, "UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s AND kind = 1", (ADMIN, G))
C.add("3 a member link ended by time: not ended", w.one("SELECT until FROM link WHERE src = %s AND dst = %s AND kind = 1", (ADMIN, G)) is None)
C.add("3 the first operator's erase: refused", code(ADMIN, "SELECT core_erase_self(%s)", ("opgroup:" + ADMIN,)) != "done" and member(ADMIN) is True)
C.add("3 the first operator's end: refused", code(ADMIN, "SELECT core_end(%s, 'person')", (ADMIN,)) == "42501" and member(ADMIN) is True)
# a group inside the operator's group: change on it is not membership (review 1)
H = w.person(9917, J({"kind": "Person", "name": "holder"}))
IG = mk(M, {"kind": "Group", "name": "inside"})
C.add("3 a member puts a group inside the operator's group", code(M, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (IG, G)) == "done")
w.link(M, H, IG, CHANGE)                                                             # H holds change on the inside group
HG = mk(H, {"kind": "Group", "name": "holder's own"}); w.link(H, H, HG, MEMBER)
C.add("3 a holder of change on a group inside links its own group in: refused, and is no operator",
      code(H, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (HG, IG)) == "42501" and member(H) is False)
C.add("3 that holder adds itself to the group inside: refused", code(H, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (H, IG)) == "42501" and member(H) is False)
w.link(H, M, HG, CHANGE)                                                             # the member may change that group
C.add("3 a member links in a group holding a person who did not consent: refused",
      code(M, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (HG, IG)) == "42501" and member(H) is False)
# an ended group on the path breaks membership (C16, review 4)
V = w.person(9918, J({"kind": "Person", "name": "via a group"}))
VG = mk(M, {"kind": "Group", "name": "path"})
C.add("3 a member puts a second group inside", code(M, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (VG, G)) == "done")
w.must(V, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (V, J({"consent": "member", "group": VG, "until": until})))
C.add("3 a person joins through it", code(M, ADD, (V, VG)) == "done" and member(V) is True)
VS = mk(V, {"kind": "Setup", "name": "via-s", "version": 1}); VT = mk(V, {"kind": "Tool", "name": "via-t", "calls": []}); w.link(V, VT, VS, IN)
DECL = "SELECT tid::text, tv, sv FROM core_declared(NULL) WHERE tid = %s"
C.add("3 a member's tool counts as the operator's (core_declared: tv and sv)", w.run(V, DECL, (VT,)) == [(VT, True, True)], w.run(V, DECL, (VT,)))
C.add("3 that group ended: the person under it is no member", code(M, "SELECT core_end(%s, 'person')", (VG,)) != "42501" and member(V) is False)
C.add("3 that group ended: its member's tool no longer counts as the operator's (core_declared walks live links, as core_operator_member)",
      all(not (r[1] or r[2]) for r in w.run(V, DECL, (VT,))), w.run(V, DECL, (VT,)))

# ---- 4 -------------------------------------------------------------------------------------------------------------------------
R = w.person(9914, J({"kind": "Identity", "name": "automation identity"}))         # the run_as an automation step acts as
GR = mk(M, {"kind": "Grant", "connection": "vexa-meetings", "person": M, "automation": R, "expires": until})
w.link(M, R, NM, CHANGE)                                                            # the automation may change the member's note
CAUSE = {"automation": R, "rev": 1, "item": GR, "depth": 1}
SG = mk(M, {"kind": "Setup", "name": "grant-s", "version": 1}); NG = mk(M, {"kind": "Note"})
for who, name in ((R, "the automation's identity"), (M, "even the Grant's person, as the caller")):
    C.add("4 under a Grant's automation (core.cause set), %s writes no loop cap" % name,
          code(who, CAP, (NM, J({"kind": "loop-cap", "limit": 9})), cause=CAUSE) == "42501")
    C.add("4 under a Grant's automation, %s writes no meter limit" % name,
          code(who, CAP, (NM, J({"meter": "x", "limit": 9})), cause=CAUSE) == "42501")
C.add("4 under a Grant's automation, the Grant's person lands nothing on «all»", code(M, LAND, (SG,), cause=CAUSE) == "42501")
C.add("4 under a Grant's automation, the Grant's person publishes nothing", code(M, PUBLISH, (NG,), cause=CAUSE) == "42501")
w.must(X, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (X, J({"consent": "member", "group": G, "until": until})))
C.add("4 under a Grant's automation, the Grant's person adds no member to the operator's group",
      code(M, ADD, (X, G), cause=CAUSE) == "42501" and member(X) is False)
C.add("4 core_is_operator: the member outside a cause yes, inside one no",
      w.run(M, "SELECT core_is_operator(%s)", (M,))[0][0] is True
      and code(M, "DO $$ BEGIN IF public.core_is_operator(public.core_caller()) THEN RAISE EXCEPTION 'operator under a cause'; END IF; END $$", cause=CAUSE) == "done")
MS = mk(M, {"kind": "Setup", "name": "cause-s", "version": 1}); MT = mk(M, {"kind": "Tool", "name": "cause-t", "calls": []}); w.link(M, MT, MS, IN)
def rows_cause(caller, sql, p, cause):
    with As(w.app, caller) as c:
        c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),)); return c.execute(sql, p).fetchall()
C.add("4 core_declared outside a cause: the member's tool is the operator's (tv, sv)", w.run(M, DECL, (MT,)) == [(MT, True, True)], w.run(M, DECL, (MT,)))
C.add("4 core_declared under a Grant's automation: no tool is the operator's (no tv, no sv), the Grant's person's own neither",
      all(not (r[1] or r[2]) for r in rows_cause(M, DECL, (MT,), CAUSE)), rows_cause(M, DECL, (MT,), CAUSE))
C.add("4 the writer check brain-api's op_writer stands on (a member, no cause) is false under a cause (core_is_operator(by))",
      rows_cause(M, "SELECT core_is_operator(%s)", (M,), CAUSE) == [(False,)])

# ---- 5 -------------------------------------------------------------------------------------------------------------------------
def owner_code(caller, sql, p=None):
    try: w.run_owner(caller, sql, p); return "done"
    except psycopg.Error as e: return e.sqlstate
ENDT = "UPDATE link SET until = now() + interval '1 hour' WHERE src = %s AND dst = %s AND kind = 1"
MOVE = "UPDATE link SET dst = %s WHERE src = %s AND dst = %s AND kind = 1"
has = lambda s, d: w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (s, d)) == 1
C.add("5 a member link carries no end by time at all (03-tables: until on kinds 2 and 3 only), even as the core's role",
      owner_code(M, ENDT, (M, G)) == "23514" and has(M, G))
OUT = mk(M, {"kind": "Group", "name": "outside"})
EG = mk(M, {"kind": "Group", "name": "empty"})
C.add("5 a member adds an empty group to the operator's group", code(M, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (EG, G)) == "done")
r5 = owner_code(M, MOVE, (OUT, M, G))
C.add("5 the last person's link moved out, next to a live empty group: refused", r5 == "23514" and has(M, G), r5)
SG = mk(M, {"kind": "Group", "name": "inner"})
Y = w.person(9915, J({"kind": "Person", "name": "inner member"}))
w.must(Y, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (Y, J({"consent": "member", "group": SG, "until": until})))
C.add("5 a person joins a group inside the operator's group",
      code(M, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (SG, G)) == "done" and code(M, ADD, (Y, SG)) == "done" and member(Y) is True)
C.add("5 with the inner member left, the direct member leaves", code(M, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (M, G)) == "done")
r5 = owner_code(Y, MOVE, (OUT, Y, SG))
C.add("5 the inner (last) person's link moved out: refused", r5 == "23514" and has(Y, SG), r5)
r5 = owner_code(Y, MOVE, (OUT, SG, G))
C.add("5 the inner group's link moved out, holding the last person: refused", r5 == "23514" and has(SG, G), r5)
r5 = owner_code(Y, MOVE, (OUT, EG, G))
C.add("5 the empty group's link moved out: refused too (no member link is ever moved)", r5 == "23514" and has(EG, G), r5)

# ---- 6 -------------------------------------------------------------------------------------------------------------------------
DB2 = "core_operator_group_prod"
su2, app2 = fresh_db(DB2); w2 = World(DB2, su2, app2)
OPx = bootstrap(DB2, "owner@opgroup-production.example")                                   # the first operator, named by address at install
G2 = w2.run(OPx, "SELECT core_key_id('operator:group')::text")[0][0]
P2 = w2.person(9922, J({"kind": "Person", "name": "second sign-in"}))
def code2(caller, sql, p=None):
    try:
        with As(w2.app, caller) as c: c.execute(sql, p)
        return "done"
    except psycopg.Error as e: return e.sqlstate
DG = str(w2.run(OPx, "SELECT core_node_new(%s)", (J({"kind": "Group", "name": "all sign-ins"}),))[0][0])
w2.must(OPx, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (OPx, DG))
w2.must(OPx, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (DG, G2))
w2.must(P2, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (P2, J({"consent": "member", "group": DG, "until": until})))
w2.run(OPx, "SELECT core_member_add(%s, %s)", (P2, DG))
C.add("6 production's shape: the operator leaves its direct link; the group holding two people is the group's one member",
      code2(OPx, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (OPx, G2)) == "done"
      and w2.one("SELECT array_agg(src::text) FROM link WHERE dst = %s AND kind = 1", (G2,)) == [DG]
      and w2.one("SELECT core_operator_member(%s)", (OPx,)) is True and w2.one("SELECT core_operator_member(%s)", (P2,)) is True)
mig = open(os.path.join(REPO, "shared", "deploy", "migrations", "53.sql")).read()
C.add("6 step 53 is a nodata step: it writes no link and refuses nothing (the gate rehearses it in one REPEATABLE READ transaction)",
      "INSERT INTO link" not in mig and "RAISE EXCEPTION 'step 53" not in mig)
C.add("6 one of the two people leaves the inner group: done", code2(P2, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (P2, DG)) == "done"
      and w2.one("SELECT core_operator_member(%s)", (P2,)) is False)
C.add("6 the last person leaving the inner group: refused", code2(OPx, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (OPx, DG)) == "42501")
OUT2 = str(w2.run(OPx, "SELECT core_node_new(%s)", (J({"kind": "Group", "name": "outside"}),))[0][0])
try: w2.run_owner(OPx, "UPDATE link SET dst = %s WHERE src = %s AND dst = %s AND kind = 1", (OUT2, OPx, DG)); r6 = "done"
except psycopg.Error as e: r6 = e.sqlstate
C.add("6 the last person's link moved out (the core's role): refused", r6 == "23514", r6)
C.add("6 the last person's end: refused", code2(OPx, "SELECT core_end(%s, 'person')", (OPx,)) == "42501" and w2.one("SELECT core_operator_member(%s)", (OPx,)) is True)
su2.close(); app2.close()

# ---- 7 -------------------------------------------------------------------------------------------------------------------------
DB3 = "core_operator_group_empty"
su3, app3 = fresh_db(DB3); w3 = World(DB3, su3, app3)
OP3 = bootstrap(DB3, "owner@opgroup-empty.example")                                   # the first operator, named by address at install
G3 = w3.run(OP3, "SELECT core_key_id('operator:group')::text")[0][0]
with su3.transaction():                                                              # SETUP ONLY: an install of step 52, its group empty
    su3.execute("SET LOCAL session_replication_role = replica")
    su3.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (OP3, G3)); su3.execute("DELETE FROM closure WHERE node = %s AND anc = %s AND kind = 1", (OP3, G3))
def code3(caller, sql, p=None):
    try:
        with As(w3.app, caller) as c: c.execute(sql, p)
        return "done"
    except psycopg.Error as e: return e.sqlstate
mem3 = lambda x: w3.one("SELECT core_operator_member(%s)", (x,))
N3 = str(w3.run(OP3, "SELECT core_node_new(%s)", (J({"kind": "Note"}),))[0][0])
C.add("7 empty group (an install of step 52): the founding id still acts as the operator (publishes)",
      mem3(OP3) is True and code3(OP3, PUBLISH, (N3,)) == "done")
P3 = w3.person(9932, J({"kind": "Person", "name": "first member"}))
w3.must(P3, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (P3, J({"consent": "member", "group": G3, "until": until})))
C.add("7 the founding id adds the first person who consented", code3(OP3, "SELECT core_member_add(%s, %s)", (P3, G3)) == "done" and mem3(P3) is True)
N3b = str(w3.run(OP3, "SELECT core_node_new(%s)", (J({"kind": "Note"}),))[0][0])
C.add("7 with a person in the group, the founding id needs membership like anyone (publishes nothing)",
      mem3(OP3) is False and code3(OP3, PUBLISH, (N3b,)) == "42501")
su3.close(); app3.close()

# ---- 8 -------------------------------------------------------------------------------------------------------------------------
# one statement that cuts O->S and S->G together: core_erase_self by P, the sole holder of change on a group S inside the operator's
# group, deletes every link of S in one DELETE. Judged on the walk before the statement, it takes the last person (and the first
# operator's id) out of the operator's group: refused (link_operator_gone, step 54)
DB4 = "core_operator_group_erase"
su4, app4 = fresh_db(DB4); w4 = World(DB4, su4, app4)
OP4 = bootstrap(DB4, "owner@opgroup-erase.example")
G4 = w4.run(OP4, "SELECT core_key_id('operator:group')::text")[0][0]
P4 = w4.person(9941, J({"kind": "Person", "name": "group owner"}))
def code4(caller, sql, p=None):
    try:
        with As(w4.app, caller) as c: c.execute(sql, p)
        return "done"
    except psycopg.Error as e: return e.sqlstate
S4 = str(w4.run(P4, "SELECT core_node_new(%s)", (J({"kind": "Group", "name": "owner's group"}),))[0][0])   # P4: its only change holder
w4.must(OP4, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (OP4, J({"consent": "member", "group": S4, "until": until})))
w4.run(P4, "SELECT core_member_add(%s, %s)", (OP4, S4))
w4.link(P4, OP4, S4, CHANGE)                                                         # for a moment, so the member may bring S4 in
C.add("8 the operator brings the group it is in, owned by P, into the operator's group",
      code4(OP4, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (S4, G4)) == "done")
C.add("8 the operator gives up its change on that group: P is its sole change holder",
      code4(OP4, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OP4, S4)) == "done"
      and w4.one("SELECT array_agg(src::text) FROM link WHERE dst = %s AND kind = 3", (S4,)) == [P4])
C.add("8 the operator leaves its direct link: it is a member through that group alone (production's shape)",
      code4(OP4, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (OP4, G4)) == "done"
      and w4.one("SELECT core_operator_member(%s)", (OP4,)) is True)
try:
    with As(w4.app, P4) as c: c.execute("SELECT core_erase_self(%s)", ("decl:" + P4,))
    r8 = "done"
except psycopg.Error as e: r8 = "%s %s" % (e.sqlstate, e.diag.message_primary)
C.add("8 P's erase (one DELETE cuts O->S and S->G): refused as the last member's removal, and the operator is still a member",
      r8.startswith("42501") and "operator's group" in r8
      and w4.one("SELECT core_operator_member(%s)", (OP4,)) is True and w4.one("SELECT count(*) FROM node WHERE id = %s", (S4,)) == 1, r8)
su4.close(); app4.close()

finish("74_operator_group", C, "operator rights are the operator group's; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "bootstrap.sql naming one operator by address; core/sql at step 53; core_app through rules and walls; core.cause as the worker sets it")
