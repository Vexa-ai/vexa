"""Ending a landed setup (core/sql/packages/kinds.sql): the setup "all"'s landing names is ended, and brought back, by the operator only, as it is
landed. `change` on it is not enough: an end takes its declarations from everyone and an undo copies them again from what is filed in
it at that moment. On a brain first-operator.sql made (the root acts as it is; a member only stepped up, access/operator_role.py):
  1 a holder of change who is no operator is refused both, and nothing of the act stays;
  2 nor do declarations filed later get in by an undo: they count only when the operator brings the setup back;
  3 a member of the operator's group not stepped up is refused both; stepped up it does both; under an automation's cause it does not;
  4 the cascade down owner links neither ends such a setup nor brings it back; once a newer version landed it takes the older one;
  5 not held back: an older version, a setup landed on a person, a setup landed nowhere, any other node;
  6 the rebuild of node_end (core_node_end_repair) still writes a missing end.
Acts run as core_app with core.caller set, as brain-api sets it; the superuser reads."""
import json, datetime
import psycopg
from lib import *

C = Checks(); J = json.dumps
DB = "core_setup_end"
su, app = fresh_db(DB); w = World(DB, su, app)
ROOT = bootstrap(DB, "root@setup-end.example")
G = w.run(ROOT, "SELECT core_key_id('operator:group')::text")[0][0]
WK = w.run(ROOT, "SELECT core_worker()::text")[0][0]
if WK is None:
    WK = w.run(ROOT, "SELECT core_key_id('core:worker')::text")[0][0]
    w.run(WK, "SELECT core_node_self(%s)", (J({"kind": "Identity", "name": "Worker"}),)); w.run_owner(ROOT, "SELECT core_worker_repair()")


def code(caller, sql, p=None, elevated=None, cause=None):
    """'done' or the refusal's SQLSTATE"""
    try:
        with As(w.app, caller) as c:
            if elevated is not None: c.execute("SELECT set_config('core.elevated', %s, true)", (str(elevated),))
            if cause: c.execute("SELECT set_config('core.cause', %s, true)", (J(cause),))
            c.execute(sql, p)
        return "done"
    except psycopg.Error as e:
        return e.sqlstate


END, UNEND, LAND = "SELECT core_end(%s, 'person')", "SELECT core_unend(%s, 'person')", "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)"
def mk(who, body): return w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
def decl(who, s, k): w.link(who, mk(who, {"kind": "GlobalDeclaration", "shape": "GlobalDeclaration/1", "key": k, "value": True}), s, IN)
def setup(who, name, version, *keys):
    s = mk(who, {"kind": "Setup", "name": name, "version": version})
    for k in keys: decl(who, s, k)
    return s
def declared(): return sorted(r[0] for r in w.run(X, "SELECT key FROM core_declarations() WHERE key LIKE 'sensor:t%%'", ()))
def copied(s): return w.one("SELECT count(*) FROM landed_decl WHERE setup = %s", (s,))
def ended(n): return w.one("SELECT count(*) FROM node_end WHERE node = %s", (n,)) == 1
def facts(n): return w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' IN ('node.end', 'node.unend')", (n,))
def queued(n): return w.one("SELECT count(*) FROM core_carry WHERE node = %s", (n,)) == 1
def cascade():
    while w.run(WK, "SELECT core_end_cascade(100)")[0][0]: pass


until = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)).isoformat()
P = w.person(9971, J({"kind": "Person", "name": "role holder"}))
X = w.person(9972, J({"kind": "Person", "name": "holds change, no operator"}))
w.must(P, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'consent')", (P, J({"consent": "member", "group": G, "until": until})))
w.run(ROOT, "SELECT core_member_add(%s, %s)", (P, G))
S = setup(ROOT, "T", 1, "sensor:t1")
w.link(ROOT, X, S, CHANGE); w.link(ROOT, P, S, CHANGE)
C.add("0 the root lands T v1 on \"all\"; X and P hold change on it", code(ROOT, LAND, (ALL, S)) == "done" and declared() == ["sensor:t1"]
      and all(w.run(i, "SELECT core_may_change(%s)", (S,))[0][0] for i in (X, P)))

# ---- 1 change is not enough ----------------------------------------------------------------------------------------------------
r = code(X, END, (S,))
C.add("1 X may not end it (42501); no end, no fact, the declaration stays", r == "42501" and not ended(S) and facts(S) == 0 and declared() == ["sensor:t1"], r)
C.add("1 the root ends it: its declarations go", code(ROOT, END, (S,)) == "done" and ended(S) and declared() == [] and copied(S) == 0)
r = code(X, UNEND, (S,))
C.add("1 X may not bring it back (42501): it stays ended, no fact, nothing declared", r == "42501" and ended(S) and facts(S) == 1 and copied(S) == 0, r)

# ---- 2 a declaration filed later ------------------------------------------------------------------------------------------------
decl(X, S, "sensor:t2")                                            # X holds change, so it may still file in it
r = code(X, UNEND, (S,))
C.add("2 X files a declaration in it and undoes the end: refused, nothing declared", r == "42501" and copied(S) == 0 and declared() == [], r)
C.add("2 the root brings it back: what is filed in it counts by the operator's act", code(ROOT, UNEND, (S,)) == "done" and declared() == ["sensor:t1", "sensor:t2"])

# ---- 3 the role, stepped up -----------------------------------------------------------------------------------------------------
r = [code(P, END, (S,)), code(P, END, (S,), elevated=X), code(P, END, (S,), elevated=P, cause={"automation": S})]
C.add("3 P, a member, not stepped up, marked as another, or under an automation's cause: refused", r == ["42501"] * 3 and not ended(S), r)
C.add("3 P stepped up ends it", code(P, END, (S,), elevated=P) == "done" and ended(S) and declared() == [])
r = [code(P, UNEND, (S,)), code(P, UNEND, (S,), elevated=P, cause={"automation": S})]
C.add("3 the undo alike: refused unmarked and under a cause", r == ["42501"] * 2 and ended(S) and copied(S) == 0, r)
C.add("3 P stepped up brings it back", code(P, UNEND, (S,), elevated=P) == "done" and declared() == ["sensor:t1", "sensor:t2"])

# ---- 4 the cascade ----------------------------------------------------------------------------------------------------------------
O = mk(X, {"kind": "Note", "name": "X's own"}); D = mk(X, {"kind": "Note", "name": "owned by it"})
w.link(X, S, O, 6); w.link(X, D, O, 6)                             # change on the source and sight of the target are enough
C.add("4 X ties it to a node of its own and ends that node: done", code(X, END, (O,)) == "done" and queued(S) and queued(D))
cascade()
C.add("4 the cascade ends X's other node, not the landed setup, which stays queued", ended(D) and not ended(S) and queued(S) and copied(S) == 2)
T1 = setup(ROOT, "U", 1, "sensor:t3"); w.link(ROOT, X, T1, CHANGE); O2 = mk(X, {"kind": "Note", "name": "another"})
w.link(X, T1, O2, 6); w.run(X, END, (O2,)); cascade()
C.add("4 a setup landed nowhere yet ends with its owner, as any record does", ended(T1))
C.add("4 ended, it does not land; its owner back, the cascade brings it back, and it lands",
      code(ROOT, LAND, (ALL, T1)) == "23514" and code(X, UNEND, (O2,)) == "done" and cascade() is None and not ended(T1)
      and code(ROOT, LAND, (ALL, T1)) == "done" and "sensor:t3" in declared())
S2 = setup(ROOT, "T", 2, "sensor:t4"); w.run(ROOT, LAND, (ALL, S2)); cascade()
C.add("4 T v2 landed: the cascade now takes v1, which the landing no longer names; v2's declaration stays",
      ended(S) and not queued(S) and "sensor:t4" in declared() and "sensor:t1" not in declared())

# ---- 5 not held back ---------------------------------------------------------------------------------------------------------------
w.run(X, UNEND, (O,)); cascade(); before = declared()
C.add("5 the older version: X ends it and brings it back, and nothing declared moves",
      [code(X, END, (S,)), code(X, UNEND, (S,))] == ["done"] * 2 and facts(S) >= 4 and declared() == before and copied(S) == 0)
M = setup(X, "Mine", 1, "sensor:t5"); w.run(X, LAND, (X, M)); N = setup(X, "Nowhere", 1)
C.add("5 X's setup landed on X, one landed nowhere, and a plain node: ended and brought back by X",
      [code(X, q, (n,)) for n in (M, N, D) for q in (END, UNEND)] == ["done"] * 6 and "sensor:t5" not in declared())
Y = w.person(9973, J({"kind": "Person", "name": "no change"}))
C.add("5 someone without change on it is refused", code(Y, END, (S2,)) == "42501" and not ended(S2))

# ---- 6 the rebuild ------------------------------------------------------------------------------------------------------------------
w.run(ROOT, END, (S2,))
su.execute("ALTER TABLE node_end DISABLE TRIGGER USER"); su.execute("DELETE FROM node_end WHERE node = %s", (S2,)); su.execute("ALTER TABLE node_end ENABLE TRIGGER USER")
n = w.run_owner(ROOT, "SELECT core_node_end_repair()")[0][0]
C.add("6 core_node_end_repair as the operator writes the missing end of a landed setup", n == 1 and ended(S2) and w.one("SELECT core_node_end_check()") == 0, n)

finish("setup_end", C, "ending a setup landed on 'all', and bringing it back, is the operator's act; the cascade leaves it alone")
