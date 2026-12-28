"""records/kept_answers.py · what is kept for a while only: answers for a resend (records/history.sql) and day counters (work/limits.sql).
  1 an answer is kept as a row and no fact, and found by its caller only
  3 nobody but the core's functions reads the table: the application role is refused, and no caller reads another's answer
  4 the term: with answers_keep_days null the worker is refused and none goes; then only those older, in slices; the worker and the operator alone let go
  5 an erase takes the kept answers of the person and of every node of theirs it deletes
  6 a use of a limit is counted and not kept; a caller with no right on the node is refused and the counter does not move
  7 a day's counter keeps its limit on itself; it goes after meters_keep_days, today's never; meter_limit_diff finds nothing"""
import json, time
import psycopg
from lib import *

w = World("core_kept_answers_rec"); C = Checks(); J = json.dumps; su = w.su
OP = w.person(1, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A, B = w.person(2, J({"kind": "Person", "name": "anna"})), w.person(3, J({"kind": "Person", "name": "ben"}))
w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
H1, H2 = "1" * 64, "2" * 64

def code(who, sql, p=()):
    try: w.run(who, sql, p); return "done"
    except psycopg.Error as e: return e.sqlstate
kept = lambda who, rid: w.run(who, "SELECT core_receipt_of(%s)", (rid,))[0][0]
keep = lambda who, rid, h=H1, a="[1]": w.run(who, "SELECT core_receipt(%s, %s, %s::jsonb)", (rid, h, a))
facts = lambda: w.one("SELECT count(*) FROM fact WHERE body->>'kind' = 'receipt' OR body ? 'meter' AND NOT body ? 'limit'")

# 1
n0 = facts(); keep(A, "after-00001")
C.add("1 an answer kept is found by its caller, and is no fact", kept(A, "after-00001") == {"ops": H1, "answer": [1]} and facts() == n0)
C.add("1 ...and by nobody else", kept(B, "after-00001") is None)

# 3
C.add("3 the application role reads, writes and deletes nothing of the table", [code(A, q) for q in ("SELECT 1 FROM receipt", "DELETE FROM receipt",
      "INSERT INTO receipt VALUES ('%s', 'forged-0001', '%s', '[]')" % (A, H1))] == ["42501"] * 3)
C.add("3 a caller reads only its own answer under an id", kept(B, "after-00001") is None and kept(A, "after-00001") is not None)

# 4
end = lambda who, n=1000: w.run(who, "SELECT core_receipts_end(%s)", (n,))[0][0]
total = lambda: w.one("SELECT count(*) FROM receipt")
t0 = total()
w.run(OP, "SELECT core_setting_set('answers_keep_days', 'null')"); w.run(OP, "SELECT core_setting_set('meters_keep_days', 'null')")
C.add("4 the term is null: the worker is refused (22023), nothing goes", code(K, "SELECT core_receipts_end(1000)") == "22023" and total() == t0)
C.add("4 only the worker and the operator let answers go", code(A, "SELECT core_receipts_end(10)") == "42501")
C.add("4 the term is a whole number of days", [code(OP, "SELECT core_setting_set('answers_keep_days', %s)", (v,)) for v in ("0", "1.5", '"3"', "3")] == ["22023"] * 3 + ["done"])
su.execute("ALTER TABLE receipt DISABLE ROW LEVEL SECURITY")   # 1,600 answers of two people, kept 4 days ago
su.execute("""INSERT INTO receipt (caller, request, ops, answer, at) SELECT CASE WHEN g %% 2 = 0 THEN %s ELSE %s END::uuid, 'old-' || g, %s,
              jsonb_build_array(g), now() - interval '4 days' FROM generate_series(1, 1600) g""", (A, B, H1))
su.execute("ALTER TABLE receipt ENABLE ROW LEVEL SECURITY")
t0 = total()
C.add("4 with a term of 3 days, those older go in slices", end(K, 1000) == 1000 and end(K, 1000) == 600 and end(K, 1000) == 0 and total() == t0 - 1600, total())
C.add("4 a newer one is kept and found", kept(A, "after-00001") is not None)
C.add("4 null again: refused, nothing goes", code(OP, "SELECT core_setting_set('answers_keep_days', 'null')") == "done" and code(K, "SELECT core_receipts_end(1000)") == "22023")

# 5
E = w.person(4, J({"kind": "Person", "name": "eve"})); keep(E, "eve-00001"); keep(E, "eve-00002")
R = w.run(E, "SELECT core_node_new(%s)::text", (J({"kind": "Agent", "name": "eve's"}),))[0][0]; keep(R, "agent-0001")   # a node of hers that calls
C.add("5 before: the person's two and her node's one", w.one("SELECT count(*) FROM receipt WHERE caller IN (%s, %s)", (E, R)) == 3)
x = app_conn(w.db)
with As(x, E): x.execute("SELECT core_erase_self(%s)", ("erase-5",))
x.close()
C.add("5 an erase takes the person's kept answers (her node stays, a tombstone)", w.one("SELECT count(*) FROM receipt WHERE caller = %s", (E,)) == 0)
C.add("5 ...and those of her node it deleted", w.one("SELECT count(*) FROM node WHERE id = %s", (R,)) == 0 and w.one("SELECT count(*) FROM receipt WHERE caller = %s", (R,)) == 0)
C.add("5 no foreign key or constraint is put on another table", w.one("SELECT count(*) FROM pg_constraint WHERE conrelid = 'receipt'::regclass AND contype = 'f'") == 0)
C.add("5 ...and nobody else's", kept(A, "after-00001") is not None)

# 6
N = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Budget"}),))[0][0]; w.link(OP, A, N, CHANGE)
w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (N, J({"meter": "nodes", "limit": 3})))
used = lambda k="nodes": w.one("SELECT used FROM meter WHERE node = %s AND key = %s", (N, k))
use = lambda who, a=1, k="nodes": code(who, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (N, J({"meter": k, "use": a})))
n0 = facts()
C.add("6 three uses are counted, and none kept as a fact", [use(A) for _ in range(3)] == ["done"] * 3 and used() == 3 and facts() == n0)
C.add("6 the fourth is over the limit", use(A) == "VX001" and used() == 3)
r = use(B, 1, "nodes"); C.add("6 a caller with no right on the node is refused, the counter as it was", r == "42501" and used() == 3, (r, used()))
C.add("6 a use where no limit is declared is refused", use(A, 1, "other") == "VX002")

# 7
today, old_day = time.strftime("%Y-%m-%d", time.gmtime()), time.strftime("%Y-%m-%d", time.gmtime(time.time() - 5 * 86400))
nl = w.one("SELECT count(*) FROM fact WHERE body ? 'limit'")
for d in (today, old_day): w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (N, J({"meter": "writes:" + d, "limit": 10})))
C.add("7 a day's limit is on its counter and is no fact", w.one("SELECT count(*) FROM fact WHERE body ? 'limit'") == nl
      and w.one("SELECT count(*) FROM meter WHERE node = %s AND key LIKE 'writes:%%' AND lim = 10", (N,)) == 2)
C.add("7 a day's counter counts", use(A, 2, "writes:" + today) == "done" and used("writes:" + today) == 2)
mend = lambda who: w.run(who, "SELECT core_meters_end(100)")[0][0]
C.add("7 the term is null: no counter goes; nor by a caller who is not the worker", mend(K) == 0 and code(A, "SELECT core_meters_end(1)") == "42501")
w.run(OP, "SELECT core_setting_set('meters_keep_days', '2')")
C.add("7 with a term of 2 days the counter of 5 days ago goes, today's stays", mend(K) == 1 and used("writes:" + today) == 2
      and w.one("SELECT count(*) FROM meter WHERE key = %s", ("writes:" + old_day,)) == 0)
C.add("7 a counter with no date never goes by the term", used() == 3)
nl = w.one("SELECT count(*) FROM fact WHERE body ? 'limit'")
w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (N, J({"meter": "writes:2026-02-30", "limit": 5})))
C.add("7 a key that ends in no real date is no day's: its limit is a fact, and the term goes on",
      w.one("SELECT count(*) FROM fact WHERE body ? 'limit'") == nl + 1 and mend(K) == 0)
C.add("7 meter_limit_diff: every counter's limit is the newest declared", w.one("SELECT count(*) FROM meter_limit_diff") == 0)
su.execute("ALTER TABLE meter DISABLE ROW LEVEL SECURITY"); su.execute("UPDATE meter SET lim = 4 WHERE node = %s AND key = 'nodes'", (N,))
C.add("7 ...and finds one that differs", w.one("SELECT count(*) FROM meter_limit_diff") == 1)
su.execute("UPDATE meter SET lim = 3 WHERE node = %s AND key = 'nodes'", (N,)); su.execute("ALTER TABLE meter ENABLE ROW LEVEL SECURITY")

finish("kept_answers", C, "kept answers and day counters: %s" % ("all hold" if C.ok else "SOME DO NOT HOLD"), {},
       "plain SQL as core_app with the caller set; the stand's superuser writes the old form of answers and reads counts only")
