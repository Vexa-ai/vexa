"""core/sql/access/operator.sql: the operator is a role, not a person. Membership of operator:group is the role; a member holds its rights
only when stepped up, i.e. in a transaction whose core.elevated names it (brain-api sets it, per transaction, only for a sign-in session with
a fresh provider sign-in). The install root (core_operator(): the identity of the seed key space, which the automated jobs and brain-api
itself act as and nobody signs in as) holds them with no mark. On a brain first-operator.sql made:
  1 root vs role: the root lands on "all", publishes and writes a loop cap with no mark; a second member P does none of it unmarked
    (as a normal person), and all of it with core.elevated = P;
  2 the mark names one identity: core.elevated naming another member, the root, "all", '1' or garbage gives P nothing; a non-member
    marked elevated gains nothing;
  3 the mark is per transaction: set_config(..., true) in one transaction is gone in the next on the same connection;
  4 under an automation's cause (core.cause, the worker's step) even a marked member and the root hold no operator right;
  5 membership itself (core_operator_member) does not depend on the mark: P is a member either way (the trust of a writer:
    core_declared's tv/sv, op_writer, the last-member keep), and an unmarked P can neither add nor remove a member of the group;
  6 the root stays a member and the last-member keep holds: P, marked, removes the root's link only while another member remains.
Acts run as core_app with core.caller set (as brain-api sets it); inspections as the superuser."""
import json, datetime
import psycopg
from lib import *

C = Checks(); J = json.dumps
DB = "core_operator_role"
su, app = fresh_db(DB); w = World(DB, su, app)
ROOT = bootstrap(DB, "root@role.example")
G = w.run(ROOT, "SELECT core_key_id('operator:group')::text")[0][0]


def code(caller, sql, p=None, elevated=None, cause=None):
    """'done' or the refusal's SQLSTATE; elevated: the value of core.elevated on the transaction (brain-api's mark), cause: core.cause"""
    try:
        with As(w.app, caller) as c:
            if elevated is not None: c.execute("SELECT set_config('core.elevated', %s, true)", (str(elevated),))
            if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),))
            c.execute(sql, p)
        return "done"
    except psycopg.Error as e:
        return e.sqlstate


def is_op(caller, elevated=None, cause=None):
    with As(w.app, caller) as c:
        if elevated is not None: c.execute("SELECT set_config('core.elevated', %s, true)", (str(elevated),))
        if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),))
        return c.execute("SELECT core_is_operator(%s::uuid)", (caller,)).fetchone()[0]


def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (J(body),))[0][0])
LAND = "INSERT INTO link (src, dst, kind) VALUES ('%s', %%s, 110)" % ALL
PUBLISH = "INSERT INTO link (src, dst, kind) VALUES ('%s', %%s, 2)" % ALL
CAP = "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'operator')"
ADD = "SELECT core_member_add(%s, %s)"
until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
P = w.person(9961, J({"kind": "Person", "name": "role holder"}))
X = w.person(9962, J({"kind": "Person", "name": "outsider"}))
Q = w.person(9963, J({"kind": "Person", "name": "would-be member"}))
w.must(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (P, J({"consent": "member", "group": G, "until": until})))
C.add("0 the root, unmarked, adds P who consented (the root is the install's own identity: no step-up)", code(ROOT, ADD, (P, G)) == "done"
      and w.one("SELECT core_operator_member(%s)", (P,)) is True)

# ---- 1 root vs role ------------------------------------------------------------------------------------------------------------
C.add("1 the root holds operator rights with no mark", is_op(ROOT) is True)
C.add("1 P, a member, unmarked: no operator rights (a normal person)", is_op(P) is False)
C.add("1 P marked core.elevated = P: operator rights", is_op(P, elevated=P) is True)
s1, s2, s3 = mk(ROOT, {"kind": "Setup", "name": "root", "version": 1}), mk(P, {"kind": "Setup", "name": "p1", "version": 1}), mk(P, {"kind": "Setup", "name": "p2", "version": 1})
C.add("1 the root lands a setup on \"all\", unmarked", code(ROOT, LAND, (s1,)) == "done")
C.add("1 P lands on \"all\", unmarked: refused", code(P, LAND, (s2,)) == "42501")
C.add("1 P lands on \"all\", marked: done", code(P, LAND, (s2,), elevated=P) == "done")
C.add("1 P publishes to \"all\", unmarked: refused", code(P, PUBLISH, (s3,)) == "42501")
C.add("1 P publishes to \"all\", marked: done", code(P, PUBLISH, (s3,), elevated=P) == "done")
nd = mk(P, {"kind": "Thing"})
C.add("1 P writes a loop cap, unmarked: refused", code(P, CAP, (nd, J({"kind": "loop-cap", "per_minute": 5}))) != "done")
C.add("1 P writes a loop cap, marked: done", code(P, CAP, (nd, J({"kind": "loop-cap", "per_minute": 5})), elevated=P) == "done")
C.add("1 core_identities (the operator's list of people): P unmarked refused, marked lists them",
      code(P, "SELECT count(*) FROM core_identities()") == "42501"
      and code(P, "SELECT 1 FROM core_identities() HAVING count(*) > 2", elevated=P) == "done")

# ---- 2 the mark names one identity ---------------------------------------------------------------------------------------------
for v, why in ((ROOT, "the root"), (X, "another person"), (ALL, "\"all\""), ("1", "'1'"), ("", "empty"), ("not-a-uuid", "garbage"), (P.upper(), "P in upper case")):
    C.add("2 P with core.elevated naming %s: no operator rights" % why, is_op(P, elevated=v) is False)
C.add("2 an outsider marked core.elevated = itself: no operator rights (not a member)", is_op(X, elevated=X) is False
      and code(X, LAND, (mk(X, {"kind": "Setup", "name": "x", "version": 1}),), elevated=X) == "42501")

# ---- 3 per transaction ---------------------------------------------------------------------------------------------------------
with w.app.transaction():
    w.app.execute("SELECT set_config('core.caller', %s, true), set_config('core.elevated', %s, true)", (P, P))
    inside = w.app.execute("SELECT core_is_operator(%s::uuid)", (P,)).fetchone()[0]
with w.app.transaction():
    w.app.execute("SELECT set_config('core.caller', %s, true)", (P,))
    after = w.app.execute("SELECT core_is_operator(%s::uuid)", (P,)).fetchone()[0]
C.add("3 the mark is transaction-local: set in one transaction, gone in the next on the same connection", inside is True and after is False)

# ---- 4 under an automation's cause ---------------------------------------------------------------------------------------------
cause = {"automation": X, "rev": 1, "item": nd, "depth": 0}
C.add("4 under core.cause a marked member holds no operator right", is_op(P, elevated=P, cause=cause) is False
      and code(P, LAND, (mk(P, {"kind": "Setup", "name": "c", "version": 1}),), elevated=P, cause=cause) == "42501")
C.add("4 under core.cause the root holds no operator right ", is_op(ROOT, cause=cause) is False)

# ---- 5 membership does not depend on the mark ----------------------------------------------------------------------------------
C.add("5 core_operator_member(P) is true marked or not", w.run(P, "SELECT core_operator_member(%s)", (P,))[0][0] is True
      and w.one("SELECT core_operator_member(%s)", (P,)) is True)
w.must(Q, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (Q, J({"consent": "member", "group": G, "until": until})))
C.add("5 P unmarked adds a consenting person to the operator's group: refused", code(P, ADD, (Q, G)) == "42501")
C.add("5 P marked adds the consenting person: done", code(P, ADD, (Q, G), elevated=P) == "done" and w.one("SELECT core_operator_member(%s)", (Q,)) is True)
DEL = "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1"
C.add("5 P unmarked removes another member: refused (no row: the walls hide the group's member links)", code(P, DEL, (Q, G)) in ("done", "42501")
      and w.one("SELECT core_operator_member(%s)", (Q,)) is True)
C.add("5 P marked removes another member: done", code(P, DEL, (Q, G), elevated=P) == "done" and w.one("SELECT core_operator_member(%s)", (Q,)) is False)

# ---- 6 the root stays; the last-member keep ------------------------------------------------------------------------------------
C.add("6 the root is still a member after P joined", w.one("SELECT core_operator_member(%s)", (ROOT,)) is True)
C.add("6 P leaves (its own link), unmarked: allowed as for any group", code(P, DEL, (P, G)) == "done" and w.one("SELECT core_operator_member(%s)", (P,)) is False)
C.add("6 the root, last member, removes itself: refused (the keep)", code(ROOT, DEL, (ROOT, G)) == "42501"
      and w.one("SELECT core_operator_member(%s)", (ROOT,)) is True)

# ---- 7 a person's own calls: a Person's own Transcripts, read as that Person at normal power (no mark, no sharing) ----------------------
SVC = w.person(9964, J({"kind": "Person", "name": "meetings automation identity"}))
TC = mk(P, {"kind": "Collection", "name": "Transcripts"})                         # account.new:transcripts: the Person's own collection
w.must(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (SVC, TC))       # the declared right: the automation files into it
TR = mk(SVC, {"kind": "Transcript", "text": "the operator's call"})
w.must(SVC, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (TR, TC))      # filed in his Transcripts, as the meetings automation does
C.add("7 P (an MCP session acting as P: unmarked, normal power) reads its own Transcript through its own collection",
      w.run(P, "SELECT core_may_see(%s)", (TR,))[0][0] is True)
C.add("7 ... with no grant to any group of P's sign-ins (no sharing needed)",
      w.one("SELECT count(*) FROM link WHERE dst IN (%s, %s) AND kind IN (2, 3) AND src NOT IN (%s, %s)", (TR, TC, P, SVC)) == 0)
C.add("7 an outsider does not see it", w.run(X, "SELECT core_may_see(%s)", (TR,))[0][0] is False)

finish("operator_role", C, "the operator is a role; rights need core.elevated naming the member (or the install root)")
