"""W3 (core/sql/54-worker-id.sql, schema step 42): the worker's own identity. Since step 54 bootstrap makes the owner, "all" and the operator's group (no worker identity), and the
worker makes it at its first start (core_worker_ensure) at the operator's seed key core:worker, its own creator, a member of nothing; core_worker_id is computed from that key and checked by verify
(core_worker_check), repaired by core_worker_repair; worker records are written by it alone, never by the operator; a fixture stand
(load.sh) gets the same node, with the fixture's checksum unchanged. Acts run as core_app with core.caller set; inspections as the
superuser. The API's 403 and caller()'s 401 are shared/deploy/proofs/test/worker_identity_stand_test.py's.
N (step 42 writes no data): on a brain as step 42 leaves one that was at step 41 (an operator, the worker's three collections, no
worker identity) nothing is refused before core_worker_ensure() runs (core_worker() NULL, the operator still writes worker records);
one call as core_app makes exactly the rows W3's step as first written would have made (compared with a twin brain that ran those
statements), a second call changes nothing, and from then on the operator is refused."""
import json
import psycopg
from lib import *
from harness import psql

C = Checks(); J = json.dumps
def code(w, caller, sql, p=None):
    """the SQLSTATE of a refusal, or 'done'"""
    try: w.run(caller, sql, p); return "done"
    except psycopg.Error as e: return e.sqlstate

# ---- 1: bootstrap makes the owner, "all", the operator's group and the Limits record; the worker makes core:worker at its first start (step 54) ---------
su, app = fresh_db("core_worker_id"); w = World("core_worker_id", su, app)
ADMIN = bootstrap("core_worker_id", "owner@worker-id.example")         # the first operator, named by address at install
WK = w.run(ADMIN, "SELECT core_key_id('core:worker')::text")[0][0]
GRP = w.run(ADMIN, "SELECT core_key_id('operator:group')::text")[0][0]
LIM = w.run(ADMIN, "SELECT core_key_id('operator:limits')::text")[0][0]
C.add("1 bootstrap makes exactly four nodes: the owner, «all», the operator's group, the owner its first member, and the Limits record (no worker identity)",
      sorted(r[0] for r in w.rows("SELECT id::text FROM node")) == sorted([ADMIN, ALL, GRP, LIM])
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind = 1", (ADMIN, GRP)) == 1, w.rows("SELECT id::text, body FROM node"))
C.add("1 before the worker's first start: core_worker() is NULL and the check reads 0 (no identity yet is no miss)",
      w.run(ADMIN, "SELECT core_worker()")[0][0] is None and w.one("SELECT core_worker_check()") == 0)
C.add("1 the worker's first start (core_worker_ensure as core_app) makes it", w.run(None, "SELECT core_worker_ensure()")[0][0] is True)
C.add("1 the worker's identity sits at the operator's seed key core:worker, its own creator",
      w.one("SELECT count(*) FROM core_identity WHERE id = %s", (WK,)) == 1 and w.one("SELECT by::text FROM node WHERE id = %s", (WK,)) == WK)
C.add("1 core_worker() answers it (as core_app)", w.run(ADMIN, "SELECT core_worker()::text")[0][0] == WK)
C.add("1 a member of nothing and in nothing; no change or member link on the operator's group (op_writer reads those: false)",
      w.one("SELECT count(*) FROM link WHERE src = %s AND kind IN (1, 5)", (WK,)) == 0
      and w.one("SELECT count(*) FROM link WHERE src = %s AND dst = %s AND kind IN (1, 3)", (WK, GRP)) == 0 and WK != w.one("SELECT core_operator()::text"))
C.add("1 the worker holds change on itself only", w.rows("SELECT dst::text, kind FROM link WHERE src = %s", (WK,)) == [(WK, 3)])
C.add("1 core_worker_check() is 0", w.one("SELECT core_worker_check()") == 0)

# ---- 2: the tie (R40 row 23) ----------------------------------------------------------------------------------------------------
OTHER = w.person(9902, J({"kind": "Person"}))
w.run_owner(ADMIN, "UPDATE core_worker_id SET id = %s", (OTHER,))
C.add("2 core_worker_id set by the owner to another identity: the check counts 2 (extra and missing)", w.one("SELECT core_worker_check()") == 2)
C.add("2 core_worker_repair() answers 2, then the check reads 0", w.run_owner(ADMIN, "SELECT core_worker_repair()")[0][0] == 2 and w.one("SELECT core_worker_check()") == 0)
G = w.run(ADMIN, "SELECT core_node_new(%s)::text", (J({"kind": "Group"}),))[0][0]
w.run(ADMIN, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')", (WK, G))   # the join stand-in (lib.World.join)
w.run(WK, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 1)", (WK, G))
C.add("2 a membership of the worker in any group: the check counts 1", w.one("SELECT core_worker_check()") == 1)
su2, app2 = fresh_db("core_worker_id2"); w2 = World("core_worker_id2", su2, app2)
OP2 = w2.person(9903, J({"kind": "Person"})); w2.run_owner(OP2, "INSERT INTO core_operator_id (id) VALUES (%s)", (OP2,))   # an operator, no core:worker node
C.add("2 a brain with an operator and no identity at the key: the check counts 0 (the worker makes it at its first start, step 54)", w2.one("SELECT core_worker_check()") == 0)
su2.close(); app2.close()

# ---- 3: the operator writes no worker record (SQL; the API's 403 and the signed statement's 401 are the stand test's) -------------
N = w.run(ADMIN, "SELECT core_node_new(%s)::text", (J({"kind": "Note"}),))[0][0]
C.add("3 the operator writing a source-worker fact on a node it changes is refused 42501",
      code(w, ADMIN, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'worker')", (N, J({"op": "run"}))) == "42501")
C.add("3 core_worker_record as the operator is refused 42501", code(w, ADMIN, "SELECT core_worker_record(%s, '{}')", (N,)) == "42501")
w.run(ADMIN, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 3)", (WK, N))
C.add("3 core_worker_record as the worker, on a node it changes, is written by it",
      code(w, WK, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (N,)) == "done"
      and w.one("SELECT by::text FROM fact WHERE node = %s AND source = 'worker'", (N,)) == WK)
su.close(); app.close()

# ---- 7: a stand from load.sh (the fixture path lib.fixture runs): the node, the check, the checksum ------------------------------
su3, app3 = fresh_db("core_worker_fx"); line = fixture("core-company", "core_worker_fx"); w3 = World("core_worker_fx", su3, app3)
OPF = w3.one("SELECT core_operator()::text")
C.add("7 load.sh: core_worker() is the fixture root's key core:worker, the check 0",
      w3.run(OPF, "SELECT core_worker()::text")[0][0] == w3.run(OPF, "SELECT core_key_id('core:worker')::text")[0][0] and w3.one("SELECT core_worker_check()") == 0)
C.add("7 load.sh: the fixture's CHECKSUM is unchanged (verified, made before worker.sql)", line.endswith("verified") or " verified" in line, line)
su3.close(); app3.close()

# ---- N: step 42 writes no data; core_worker_ensure() at start makes what the step would have made ------------------------------
KEYS = ("worker:queue", "worker:stops", "worker:automations")
def brain_at_42(db):
    """a brain as step 42 leaves one that was at step 41: the operator's person node, "all", core_operator_id (bootstrap.sql before
    W3) and the worker's three collections at the operator's keys (its seeds); no worker identity: the step writes none"""
    su_, app_ = fresh_db(db); x = World(db, su_, app_)
    op = x.person(9910, J({"kind": "Person"}))
    x.mk(op, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
    x.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (op,))
    cols = [x.run(op, "SELECT id::text FROM core_node_key(%s, %s)", (k, J({"kind": "Collection", "name": k})))[0][0] for k in KEYS]
    return x, op, cols
def rows_of(x, wk, cols):
    """the identity's rows, without ids and times: its node, its links, core_worker_id, and the facts written on it and its collections"""
    return (x.rows("SELECT id::text, body, by::text FROM node WHERE id = %s", (wk,)),
            sorted(x.rows("SELECT src::text, dst::text, kind, until IS NULL FROM link WHERE src = %s OR dst = %s", (wk, wk))),
            x.rows("SELECT id::text FROM core_worker_id"),
            sorted(x.rows("SELECT node::text, by::text, source, body->>'op', body->>'kind' FROM fact WHERE by = %s OR node = %s OR node = ANY(%s::uuid[])",
                          (wk, wk, cols))))
def counts(x): return x.rows("SELECT (SELECT count(*) FROM node), (SELECT count(*) FROM link), (SELECT count(*) FROM fact), (SELECT count(*) FROM core_worker_id)")[0]

wa, OPA, COLA = brain_at_42("core_worker_nd")
WKA = wa.run(OPA, "SELECT core_key_id('core:worker')::text")[0][0]
C.add("N before ensure: core_worker() is NULL, as core_app, and the check reads 0 (a missing identity is no miss since step 54)",
      wa.run(OPA, "SELECT core_worker()")[0][0] is None and wa.one("SELECT core_worker_check()") == 0)
C.add("N before ensure: the read caller() makes answers None (nothing is refused)",
      wa.run(None, "SELECT CASE WHEN to_regprocedure('core_worker()') IS NULL THEN NULL ELSE core_worker() END")[0][0] is None)
C.add("N before ensure: the operator still writes a worker record (the step-25 rule: code of step 41 runs on step 42)",
      code(wa, OPA, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (COLA[0],)) == "done")
C.add("N before ensure: anyone else is refused 42501", code(wa, fid(9911), "SELECT core_worker_record(%s, '{}')", (COLA[0],)) == "42501")
n0 = counts(wa)
lc = app_conn("core_worker_nd"); lc.autocommit = True               # as the listener's session: core_app, autocommit, no caller set
made1 = lc.execute("SELECT core_worker_ensure()").fetchone()[0]; n1 = counts(wa)
made2 = lc.execute("SELECT core_worker_ensure()").fetchone()[0]; n2 = counts(wa); lc.close()
got = rows_of(wa, WKA, COLA)
C.add("N ensure, as core_app with no caller: true, and it wrote one node, its self link, three grants and one core_worker_id row",
      made1 is True and n1[0] == n0[0] + 1 and n1[1] == n0[1] + 4 and n1[3] == 1, (made1, n0, n1))
C.add("N a second ensure: false, and nothing written", made2 is False and n2 == n1, (made2, n1, n2))
C.add("N after ensure: core_worker() is the operator's key core:worker, the check 0",
      wa.run(OPA, "SELECT core_worker()::text")[0][0] == WKA and wa.one("SELECT core_worker_check()") == 0)
C.add("N after ensure: the operator is refused 42501, the worker writes on its collections",
      code(wa, OPA, "SELECT core_worker_record(%s, '{}')", (COLA[0],)) == "42501"
      and all(code(wa, WKA, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (cid,)) == "done" for cid in COLA))
C.add("N ensure puts the caller back as it found it", wa.run(OPA, "SELECT core_worker_ensure(), core_caller()::text")[0] == (False, OPA))
wb, OPB, COLB = brain_at_42("core_worker_nd2")                        # the twin: the step's data statements, as W3's text first wrote them
code(wb, OPB, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (COLB[0],))   # the twin of the record wa's operator wrote before ensure
with As(wb.su, None) as x:
    for st in ("SET LOCAL ROLE core_app", "SELECT set_config('core.caller', core_operator()::text, true)",
               "SELECT set_config('core.caller', core_key_id('core:worker')::text, true)", "SELECT core_node_self('{\"kind\":\"Identity\",\"name\":\"Worker\"}')",
               "SELECT set_config('core.caller', core_operator()::text, true)", "SET LOCAL ROLE core_owner", "SELECT core_worker_repair()",
               "SET LOCAL ROLE core_app", "INSERT INTO link (src, dst, kind) SELECT core_worker(), n.id, 3 FROM node n "
               "WHERE n.id IN (core_key_id('worker:queue'), core_key_id('worker:stops'), core_key_id('worker:automations'))"): x.execute(st)
want = rows_of(wb, WKA, COLB)
C.add("N ensure made the same rows as the step's data statements on a twin brain (node, links, core_worker_id, their records)",
      got == want and len(got[1]) == 4 and COLA == COLB, (got, want))
wa.su.close(); wa.app.close(); wb.su.close(); wb.app.close()

finish("63_worker_id", C, "the worker's own identity: made at the worker's first start and by load.sh, computed from the seed key, checked and repaired; worker records are its alone",
       {}, "core/sql at step 42; bootstrap.sql with one admin; core_app through rules and walls; the fixture core-company; a brain at step 42 before core_worker_ensure (nodata)")
