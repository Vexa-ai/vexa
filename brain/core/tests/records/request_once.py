"""records/request_once.py · a write applies once per request id (core/sql/records/history.sql: receipt_once).
The receipt is a row of receipt, kept once by receipt_once; a hook fact once by fact_once; core_receipt_of probes the receipt; core_grant_ended names an
ended grant or a removed membership only where the caller already sees it; node_edit's stale RAISE names node_rev."""
import json, threading
import psycopg
from lib import *

w = World("core_request"); su = w.su; C = Checks()
run = w.run
J = json.dumps
H1, H2 = "1" * 64, "2" * 64                              # two ops hashes (core_receipt takes 64 hex characters)
A = w.person(1, J({"kind": "Person", "name": "A"})); B = w.person(2, J({"kind": "Person", "name": "B"}))
def own(caller, name):
    return str(run(caller, "SELECT core_node_new(%s)", (J({"kind": "Item", "name": name}),))[0][0])
def code(fn):
    """(sqlstate, constraint) of the refusal fn raises, or ('done', None)"""
    try: fn(); return "done", None
    except psycopg.Error as e: return e.sqlstate, e.diag.constraint_name
def kept(caller, rid): return run(caller, "SELECT core_receipt_of(%s)", (rid,))[0][0]
def keep(caller, rid, h=H1, answer="[]"): return run(caller, "SELECT core_receipt(%s, %s, %s::jsonb)", (rid, h, answer))
HOOK = "INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)"

# 1 · a hook sent twice is still 23505, now under fact_once; a hook and a receipt with equal ids on one node don't collide
hook = lambda: run(A, HOOK, (A, J({"kind": "hook", "event_id": "same-id-01"}), "broker:c1"))
r = code(hook); C.add("1 a first hook is kept", r == ("done", None), r)
C.add("1 the same hook sent again is 23505 on fact_once", code(hook) == ("23505", "fact_once"))
C.add("1 a receipt whose request id equals that event id is kept beside it", code(lambda: keep(A, "same-id-01")) == ("done", None))
C.add("1 its answer is read back as {ops, answer}", kept(A, "same-id-01") == {"ops": H1, "answer": []}, kept(A, "same-id-01"))
C.add("1 a hook whose body also carries that request is keyed by its event id, not by request",
      code(lambda: run(A, HOOK, (A, J({"kind": "hook", "event_id": "other-01", "request": "same-id-01"}), "broker:c1"))) == ("done", None))

# 2 · two transactions, one request id, a barrier before commit: the second waits on the index entry
def twin(end):
    a, b = app_conn(w.db), app_conn(w.db); out = {}
    a.execute("BEGIN"); a.execute("SELECT set_config('core.caller', %s, true)", (A,))
    a.execute("SELECT core_receipt(%s, %s, '[1]'::jsonb)", ("race-" + end, H1))
    bar = threading.Barrier(2)
    def second():
        bar.wait()
        try:
            with As(b, A) as x: x.execute("SELECT core_receipt(%s, %s, '[2]'::jsonb)", ("race-" + end, H2)); out["r"] = ("done", None)
        except psycopg.Error as e: out["r"] = (e.sqlstate, e.diag.constraint_name)
    t = threading.Thread(target=second); t.start(); bar.wait(); time.sleep(0.4); out["waited"] = t.is_alive()
    a.execute(end); t.join(); a.close(); b.close()
    return out
r = twin("COMMIT")
C.add("2 the second waits on the first's key, and gets 23505 receipt_once when the first commits", r["waited"] and r["r"] == ("23505", "receipt_once"), r)
C.add("2 the first's answer is the one kept", kept(A, "race-COMMIT") == {"ops": H1, "answer": [1]})
r = twin("ROLLBACK")
C.add("2 when the first rolls back, the second goes through", r["waited"] and r["r"] == ("done", None), r)
C.add("2 and the second's answer is the one kept", kept(A, "race-ROLLBACK") == {"ops": H2, "answer": [2]})

# 3 · a fact a caller writes with kind receipt (not source core) neither blocks that id nor is answered
r = code(lambda: run(A, HOOK, (A, J({"kind": "receipt", "request": "forged-01", "ops": H1, "answer": [9]}), "a-caller")))
C.add("3 a caller's own receipt-shaped fact is written (it is not the core's record)", r == ("done", None), r)
C.add("3 core_receipt_of does not answer it", kept(A, "forged-01") is None)
C.add("3 nor does it block the id: the core's receipt is kept", code(lambda: keep(A, "forged-01")) == ("done", None))
C.add("3 a caller may not write source core itself", code(lambda: run(A, HOOK, (A, J({"kind": "receipt", "request": "forged-02", "ops": H1, "answer": []}), "core")))[0] == "42501")
C.add("3 another caller reads nothing under A's id", kept(B, "forged-01") is None)
C.add("3 a bad id, ops or answer is 22023", [code(lambda: keep(A, x, h, a))[0] for x, h, a in
      (("short", H1, "[]"), ("bad id here!", H1, "[]"), ("good-id-01", "x" * 64, "[]"), ("good-id-02", H1, "{}"))] == ["22023"] * 4)
C.add("3 with no caller set: 42501", code(lambda: keep(None, "nobody-01"))[0] == "42501")

# 4 · core_grant_ended: what the caller may already see, never more
ended = lambda caller, n: run(caller, "SELECT core_grant_ended(%s)", (n,))[0][0]
until = lambda s, d, k: w.one("SELECT until FROM link WHERE src = %s AND dst = %s AND kind = %s", (s, d, k))
past = "UPDATE link SET until = now() - interval '1 minute' WHERE src = %s AND dst = %s AND kind = %s"
X = own(B, "x")
w.link(B, A, X, SEE); w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')", (A, X))
C.add("4 NULL while the caller may change", ended(A, X) is None)
w.must(B, past, (A, X, CHANGE))
C.add("4 its change grant's end once it has passed, the see grant kept", ended(A, X) == until(A, X, CHANGE), (ended(A, X), until(A, X, CHANGE)))
K, Y = own(B, "k"), own(B, "y")
w.link(B, Y, K, IN); w.link(B, A, Y, SEE)
w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 3, now() + interval '1 hour')", (A, K)); w.must(B, past, (A, K, CHANGE))
C.add("4 the end of a change grant on a collection the node is in", ended(A, Y) == until(A, K, CHANGE), (ended(A, Y), until(A, K, CHANGE)))
G, V = own(B, "g"), own(B, "v")
w.link(B, G, G, SEE); w.link(B, G, V, CHANGE); w.link(B, A, V, SEE); w.join(B, A, G)
C.add("4 NULL while a member of a group with change", ended(A, V) is None)
w.unlink(A, A, G, MEMBER)
gone = w.one("SELECT max(at) FROM fact WHERE node = %s AND source = 'core' AND body->>'op' = 'link.remove' AND body->>'kind' = '1'", (A,))
C.add("4 the removal time once its member link is removed while it still sees the node", ended(A, V) == gone, (ended(A, V), gone))
w.join(B, A, G)
C.add("4 NULL again once it is a member again", ended(A, V) is None)
Z = own(B, "z")
w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 hour')", (A, Z)); w.must(B, past, (A, Z, SEE))
C.add("4 seeing nothing: its own ended see grant's end", ended(A, Z) == until(A, Z, SEE), (ended(A, Z), until(A, Z, SEE)))
G2, Z2 = own(B, "g2"), own(B, "z2")
w.link(B, G2, G2, SEE); w.join(B, A, G2)
w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 hour')", (G2, Z2)); w.must(B, past, (G2, Z2, SEE))
C.add("4 seeing nothing: NULL for a group's ended see grant", ended(A, Z2) is None)
G3, Z3 = own(B, "g3"), own(B, "z3")
w.link(B, G3, G3, SEE); w.link(B, G3, Z3, CHANGE); w.join(B, A, G3); w.unlink(A, A, G3, MEMBER)
C.add("4 seeing nothing: NULL for a removed membership", ended(A, Z3) is None)
C.add("4 NULL for a node it may change, and for NULL", ended(A, A) is None and ended(A, None) is None)

# 5 · a stale edit's 23514 carries node_rev; other 23514s don't
N1, N2 = own(A, "n1"), own(A, "n2")
r = code(lambda: run(A, "UPDATE node SET body = %s, rev = rev WHERE id = %s", (J({"kind": "Item", "name": "again"}), N1)))
C.add("5 a stale edit is 23514 with constraint node_rev", r == ("23514", "node_rev"), r)
w.link(A, N1, N2, IN)
r = code(lambda: run(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (N2, N1)))
C.add("5 another 23514 (an in cycle) names no constraint", r == ("23514", None), r)

# 6 · a dry-run erase leaves a group's hook rows and its members: core_erase_self run and rolled back, as once() rolls a dry run back
HE = w.person(3, J({"kind": "Person", "name": "E"})); HM = w.person(4, J({"kind": "Person", "name": "M"}))
HG = own(HE, "hooked group"); w.link(HE, HG, HG, SEE); w.join(HE, HM, HG)
run(HE, HOOK, (HG, J({"kind": "group-hook", "hook_id": "h-6"}), "connections"))
HOOKS = "SELECT count(*) FROM fact WHERE node = %s AND source = 'connections' AND body->>'kind' = 'group-hook'"
MEMBERS = "SELECT count(*) FROM link WHERE dst = %s AND kind = 1"
def counts(x): return tuple(x.execute(q, (HG,)).fetchone()[0] for q in (HOOKS, MEMBERS))
before = counts(su)
x = app_conn(w.db)
with x.transaction(force_rollback=True):
    x.execute("SELECT set_config('core.caller', %s, true)", (HE,))
    seen = counts(x); x.execute("SELECT core_erase_self(%s)", ("dry-6",)); mid = counts(x)
x.close()
after = counts(su)
C.add("6 inside the erase's own transaction the group's hook rows and members are gone", seen == before == (1, 1) and mid == (0, 0), (before, seen, mid))
C.add("6 a dry-run erase leaves them: hook rows and members as before (count before == count after)", after == before, (before, after))

finish("request_once", C, "a write applies once per request id; %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL by core_app with the caller in core.caller; the stand's superuser reads link ends and record times for comparison only")
