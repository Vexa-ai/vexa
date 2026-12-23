"""Step 23 (core/sql/33-bounded.sql): a bounded caller acts only on what it was granted, passes no right on, owns nothing it makes.
,. Every act under test runs as core_app with core.caller (and core.bounded) set, as
brain-api sets them. Hostile cases first are what an earlier test found open (a task granted "all" see: 201).
Run: BOUNDED_DSN="host=... port=... dbname=brain user=core_app password=..." python core/tests/33_bounded.py   (a stand with core/sql
installed and a fixture that brings "all" and its admin, e.g. core/api/stand-up.sh db), or from shared/checks/check through lib."""
import datetime, os, sys, uuid
import psycopg

ALL = "00000000-0000-0000-0000-000000000001"
DSN = os.environ.get("BOUNDED_DSN"); DSN_FROM_CHECK = DSN is None
if DSN is None:                                      # inside shared/checks/check: a fresh database of our own
    from lib import fresh_db
    _owner, _app = fresh_db("core_bounded"); _app.close(); _owner.close()
    from harness import dsn as _dsn
    DSN = _dsn("core_bounded", "core_app", "spike")
OWNER = os.environ.get("BOUNDED_OWNER_DSN", DSN.replace("user=core_app", "user=spike"))   # inspections only, never an act under test
def look(sql, args=()):
    with psycopg.connect(OWNER, autocommit=True) as c: return c.execute(sql, args).fetchall()
rows = []
names = []
def check(name, ok, detail=""):
    rows.append(bool(ok)); names.append(name); print(("ok   " if ok else "FAIL ") + name + (("  · " + str(detail)[:200]) if detail and not ok else ""), flush=True)

def run(caller, sql, args=(), bounded=None):
    """-> ("ok", rows) or ("refused", sqlstate): one transaction as `caller`, bounded until `bounded` (a timestamp text) or not"""
    with psycopg.connect(DSN, autocommit=True) as c:
        try:
            with c.transaction():
                c.execute("SELECT set_config('core.caller', %s, true)", (caller,))
                if bounded is not None: c.execute("SELECT set_config('core.bounded', %s, true)", (bounded,))
                cur = c.execute(sql, args)
                return "ok", (cur.fetchall() if cur.description else cur.rowcount)
        except psycopg.Error as e:
            return "refused", e.sqlstate

def ts(**kw): return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(**kw)).isoformat()
def refused(r): return r[0] == "refused"
def okay(r): return r[0] == "ok"
def edit(caller, node, name, bounded=None):
    return run(caller, "UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", ('{"kind":"Card","name":"%s"}' % name, node), bounded)

with psycopg.connect(DSN, autocommit=True) as c:
    c.execute("SELECT set_config('core.caller', %s, false)", (ALL,))
OP = run(ALL, "SELECT core_operator()")[1][0][0]
if OP is None:                                        # shared/checks/check's fresh database names no operator (a stand's fixture does): name one,
    OP = str(uuid.uuid4())                            # as 15_public does, an ordinary identity recorded in core_operator_id
    assert run(OP, "SELECT core_node_self(%s)", ('{"kind":"Person","name":"operator"}',))[0] == "ok"
    with psycopg.connect(OWNER, autocommit=True) as c: c.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
OP = str(OP)
B = ts(hours=1)                                       # the task's bounded time
P = str(uuid.uuid4())                                 # the task person (an ordinary identity)
check("task person makes its own node, bounded (own person node keeps today's path)", okay(run(P, "SELECT core_node_self(%s)", ('{"kind":"Person","name":"task"}',), B)))
check("it is an identity", look("SELECT EXISTS (SELECT 1 FROM core_identity WHERE id = %s)", (P,))[0][0] is True)
CARD = str(run(OP, "SELECT core_node_new(%s)", ('{"kind":"Card","name":"card"}',))[1][0][0])
OTHER = str(run(OP, "SELECT core_node_new(%s)", ('{"kind":"Document","name":"other"}',))[1][0][0])
COLL = str(run(OP, "SELECT core_node_new(%s)", ('{"kind":"Collection","name":"coll"}',))[1][0][0])
GRP = str(run(OP, "SELECT core_node_new(%s)", ('{"kind":"Group","name":"grp"}',))[1][0][0])
G = ts(hours=2)
check("operator grants the task a timed change on the card", okay(run(OP, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, %s)", (P, CARD, G))))
check("operator grants the task a timed change on a collection (to test filing)", okay(run(OP, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, %s)", (P, COLL, G))))

# rightful
check("bounded task edits its card", okay(edit(P, CARD, "edited", B)))
check("bounded task adds a fact on its card", okay(run(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'task')", (CARD, '{"kind":"progress"}'), B)))
check("its edit is stamped by the task", str(look("SELECT by FROM node WHERE id = %s", (CARD,))[0][0]) == P)
check("a relation link (kind 129) from its card to a node it sees: today's rule, allowed", okay(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 129)", (CARD, P), B)))

# hostile: B1 (no right passed on)
check("B1 bounded task grants «all» see on its card: refused (201)", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (ALL, CARD), B)))
check("B1 grants «all» change on its card: refused", refused(run(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, %s)", (ALL, CARD, G), B)))
check("B1 grants another person see on its card: refused", refused(run(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, %s)", (OP, CARD, G), B)))
check("B1 extends its own grant: refused", refused(run(P, "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = 3", (ts(hours=20), P, CARD), B)))
check("B1 makes its own grant lasting: refused", refused(run(P, "UPDATE link SET until = NULL WHERE src = %s AND dst = %s AND kind = 3", (P, CARD), B)))
check("B1 ends the operator's change on its card: refused", refused(run(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OP, CARD), B)))
check("B1 shortens the operator's change: refused", refused(run(P, "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = 3", (ts(minutes=5), OP, CARD), B)))
check("B1 files its card in a collection it may change: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (CARD, COLL), B)))
check("B1 adds a member link: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (P, GRP), B)))
check("edit outside its grants: refused or no row", refused(edit(P, OTHER, "hijack", B)) or edit(P, OTHER, "hijack", B)[1] == 0)

# B2, B3: what it makes is the operator's
r = run(P, "SELECT core_node_new(%s)", ('{"kind":"Document","name":"made by task"}',), B); check("bounded task makes a node", okay(r), r)
N = str(r[1][0][0]) if okay(r) else None
if N:
    check("B2 the core records the operator as its creator", str(look("SELECT holder FROM core_creator WHERE node = %s", (N,))[0][0]) == OP)
    links = look("SELECT src::text, until IS NULL FROM link WHERE dst = %s AND kind IN (2, 3) ORDER BY 2", (N,))
    check("B2 the maker holds a timed change, the operator a lasting one", sorted(links) == sorted([(P, False), (OP, True)]), links)
    check("B2 its create record still names the task", str(look("SELECT by FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'node.create'", (N,))[0][0]) == P)
    check("B2 the task may edit what it made", okay(run(P, "UPDATE node SET body = '{\"kind\":\"Document\",\"name\":\"x\"}', rev = rev + 1 WHERE id = %s", (N,), B)))
    check("B1 it grants «all» see on what it made: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (ALL, N), B)))
    check("B3 it writes a lasting change for itself on what it made: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (P, N), B)))
    check("B3 it writes a second operator change by hand: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (OP, N), B)))
    check("B1 it ends the operator's change on what it made: refused", refused(run(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (OP, N), B)))
    check("B2 both links on what it made are stamped by = operator (review 1)", look("SELECT count(*) FROM link WHERE dst = %s AND kind = 3 AND by = %s", (N, OP))[0][0] == 2)
    check("no stale filing for the task right after it makes a node (review 1)", look("SELECT count(*) FROM core_filing_stale() WHERE writer = %s", (P,))[0][0] == 0)
    check("B1 the task shortens its own link on what it made: allowed", okay(run(P, "UPDATE link SET until = %s WHERE src = %s AND dst = %s AND kind = 3", (ts(minutes=50), P, N), B)))
    check("B1 it lands a setup (kind 110) on what it made: refused", refused(run(P, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (N, CARD), B)))
    # review 1's exploit: someone else also holds a lasting change; the task drops its own link; the operator must keep its own
    ALICE = str(uuid.uuid4()); run(ALICE, "SELECT core_node_self('{\"kind\":\"Person\",\"name\":\"alice\"}')")
    check("the operator grants Alice a lasting change on what the task made", okay(run(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (ALICE, N))))
    N2 = str(run(P, "SELECT core_node_new('{\"kind\":\"Note\",\"name\":\"second\"}')", (), B)[1][0][0])
    run(OP, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (ALICE, N2))
    check("B1 the task drops its own link on the second node", okay(run(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, N2), B)))
    check("the operator keeps its lasting change on it (no sweep)", look("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3 AND until IS NULL", (OP, N2))[0][0] == 1)
    check("and the operator still changes it", okay(run(OP, "UPDATE node SET body = '{\"kind\":\"Note\",\"name\":\"kept\"}', rev = rev + 1 WHERE id = %s", (N2,))) and run(OP, "UPDATE node SET body = '{\"kind\":\"Note\",\"name\":\"kept2\"}', rev = rev + 1 WHERE id = %s", (N2,))[1] == 1)
    check("the operator ends the task's change on what it made (task end)", okay(run(OP, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, N))))
    check("then the task cannot edit it", refused(run(P, "UPDATE node SET body = '{\"kind\":\"Document\",\"name\":\"y\"}', rev = rev + 1 WHERE id = %s", (N,), B)) or
          run(P, "UPDATE node SET body = '{\"kind\":\"Document\",\"name\":\"y\"}', rev = rev + 1 WHERE id = %s", (N,), B)[1] == 0)
    check("the operator still changes it", okay(run(OP, "UPDATE node SET body = '{\"kind\":\"Document\",\"name\":\"z\"}', rev = rev + 1 WHERE id = %s", (N,))))

# the bounded mark is never ignored
check("core.bounded unreadable: refused", refused(run(P, "SELECT core_node_new('{\"kind\":\"Note\"}')", (), "soon")))
check("core.bounded in the past: refused", refused(run(P, "SELECT core_node_new('{\"kind\":\"Note\"}')", (), ts(minutes=-1))))
check("core.bounded over 3 hours away: refused (review 3)", refused(run(P, "SELECT core_node_new('{\"kind\":\"Note\"}')", (), ts(hours=4))))
check("the operator as a bounded caller makes nothing (fails closed)", refused(run(OP, "SELECT core_node_new('{\"kind\":\"Note\"}')", (), B)))
check("core_app may not call core_bounded_until itself", refused(run(P, "SELECT core_bounded_until()", (), B)))

# B1: giving up its own grant is allowed
check("B1 the task gives up its own grant on the collection", okay(run(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, COLL), B)))
# unbounded callers: today's rules unchanged (the same person without the mark, as measured before)
# (not "all": from step 22 only the operator's side publishes, for every caller; a grant to a person is the bounded difference)
check("unbounded, the same person grants another person see on its card: allowed as today", okay(run(P, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, %s)", (OP, CARD, G))))
M = str(run(P, "SELECT core_node_new('{\"kind\":\"Note\",\"name\":\"unbounded\"}')")[1][0][0])
check("unbounded, what it makes is its own as today", str(look("SELECT holder FROM core_creator WHERE node = %s", (M,))[0][0]) == P)
# task end: the operator ends the card grant; links the task wrote that the operator keeps survive the sweep
check("operator ends the task's card grant", okay(run(OP, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 3", (P, CARD))))
check("after the end the task cannot edit its card", refused(edit(P, CARD, "late", B)) or edit(P, CARD, "late", B)[1] == 0)
if N:
    check("the operator's change on what the task made survives the sweep", look("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 3 AND until IS NULL", (OP, N))[0][0] == 1)
if N:
    check("after task end, the operator keeps every node the task made, beside Alice", look("SELECT count(*) FROM link WHERE src = %s AND dst = ANY(%s::uuid[]) AND kind = 3 AND until IS NULL", (OP, [N, N2]))[0][0] == 2)
    check("core_filing_stale names nothing the task wrote", look("SELECT count(*) FROM core_filing_stale() WHERE writer = %s", (P,))[0][0] == 0)
n = sum(rows); print("33_bounded %d/%d" % (n, len(rows)))
if DSN_FROM_CHECK:                                    # inside shared/checks/check: the result file every test writes (lib.finish)
    from lib import finish
    class _C: pass
    R = _C(); R.ok = n == len(rows); R.rows = [{"name": k, "ok": v} for k, v in zip(names, rows)]
    finish("33_bounded", R, "bounded caller: acts only on what it was granted, passes no right on, owns nothing it makes; %s"
           % ("all hold" if R.ok else "SOME DO NOT HOLD"), {}, "plain SQL by core_app with core.caller and core.bounded; a fresh database; an operator named in core_operator_id")
sys.exit(0 if n == len(rows) else 1)
