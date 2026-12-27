"""records/kept_answers.py · what is kept for a while only: answers for a resend (records/history.sql) and day counters (work/limits.sql).
  1 an answer kept as a fact before the receipt table is still found, by its caller only; one kept now is a row and no fact
  2 the fill copies the old ones in batches while writers write; the check then finds nothing, and the repair puts back a changed row
  3 nobody but the core's functions reads the table: the application role is refused, and no caller reads another's answer
  4 the term: none goes while answers_keep_days is unset; then only those older, in slices; the worker and the operator alone let go
  5 an erase takes the kept answers of the person and of every node of theirs it deletes
  6 a use of a limit is counted and not kept; a caller with no right on the node is refused and the counter does not move
  7 a day's counter keeps its limit on itself; it goes after meters_keep_days, today's never; meter_limit_diff finds nothing"""
import json, threading, time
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
def old(who, rid, n=1):
    """answers kept the way they were before the table: core facts on the caller's node (past the triggers, as a brain before this step)"""
    su.execute("SET session_replication_role = replica")
    su.execute("""INSERT INTO fact (node, body, source, by) SELECT %s::uuid, jsonb_build_object('kind', 'receipt', 'request', %s::text || g, 'ops', %s::text, 'answer', jsonb_build_array(g)),
                  'core', %s::uuid FROM generate_series(1, %s::int) g""", (who, rid, H1, who, n))
    su.execute("SET session_replication_role = origin")
facts = lambda: w.one("SELECT count(*) FROM fact WHERE body->>'kind' = 'receipt' OR body ? 'meter' AND NOT body ? 'limit'")

# 1
old(A, "before-0000-", 1)
C.add("1 an answer kept as a fact before is found by its caller", kept(A, "before-0000-1") == {"ops": H1, "answer": [1]}, kept(A, "before-0000-1"))
C.add("1 ...and by nobody else", kept(B, "before-0000-1") is None)
n0 = facts(); keep(A, "after-00001")
C.add("1 an answer kept now is found, and is no fact", kept(A, "after-00001") == {"ops": H1, "answer": [1]} and facts() == n0)

# 2 · 1,600 old answers of two people, the fill against 8 writers of new ones
old(A, "fill-a-", 800); old(B, "fill-b-", 800)
C.add("2 before the fill, a missing row is no fault", w.one("SELECT core_receipt_check()") == 0, w.one("SELECT count(*) FROM core_receipt_diff()"))
stop = threading.Event()
def writer(i):
    c = w.session(A if i % 2 else B); j = 0
    while not stop.is_set():
        c.execute("SELECT core_receipt(%s, %s, '[0]'::jsonb)", ("race-%d-%05d" % (i, j), H2)); j += 1
    c.close()
ts = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
for t in ts: t.start()
copied, calls = 0, 0
while not w.one("SELECT coalesce(bool_or(done), false) FROM receipt_fill"):
    copied += w.run(OP, "SELECT core_receipt_fill_more(5)")[0][0]; calls += 1
stop.set()
for t in ts: t.join()
C.add("2 the fill copied every old answer, in several calls", copied == 1601 and calls > 1, (copied, calls))
C.add("2 after a fill that raced with writes the check finds nothing", w.one("SELECT core_receipt_check()") == 0, w.rows("SELECT * FROM core_receipt_diff() LIMIT 3"))
C.add("2 the old answers read the same from the rows", kept(B, "fill-b-800") == {"ops": H1, "answer": [800]})
su.execute("ALTER TABLE receipt DISABLE ROW LEVEL SECURITY"); su.execute("UPDATE receipt SET answer = '[9]' WHERE request = 'fill-a-7'")
C.add("2 a row changed by hand is found and repaired", w.one("SELECT core_receipt_check()") == 1 and w.one("SELECT core_receipt_repair()") == 1
      and w.one("SELECT core_receipt_check()") == 0 and kept(A, "fill-a-7") == {"ops": H1, "answer": [7]})
su.execute("ALTER TABLE receipt ENABLE ROW LEVEL SECURITY")
C.add("2 a second fill finds nothing to do", w.run(OP, "SELECT core_receipt_fill_more(50)")[0][0] == 0)

# 3
C.add("3 the application role reads, writes and deletes nothing of the table", [code(A, q) for q in ("SELECT 1 FROM receipt", "DELETE FROM receipt",
      "INSERT INTO receipt VALUES ('%s', 'forged-0001', '%s', '[]')" % (A, H1))] == ["42501"] * 3)
C.add("3 ...nor of the fill's place", code(A, "INSERT INTO receipt_fill (node) VALUES (NULL)") == "42501")
C.add("3 a caller reads only its own answer under an id", kept(B, "fill-a-1") is None and kept(A, "fill-a-1") is not None)

# 4
end = lambda who, n=1000: w.run(who, "SELECT core_receipts_end(%s)", (n,))[0][0]
total = lambda: w.one("SELECT count(*) FROM receipt")
t0 = total()
C.add("4 no term set: nothing goes", end(K) == 0 and total() == t0)
C.add("4 only the worker and the operator let answers go", code(A, "SELECT core_receipts_end(10)") == "42501")
C.add("4 the term is a whole number of days", [code(OP, "SELECT core_setting_set('answers_keep_days', %s)", (v,)) for v in ("0", "1.5", '"3"', "3")] == ["22023"] * 3 + ["done"])
su.execute("ALTER TABLE receipt DISABLE ROW LEVEL SECURITY"); su.execute("UPDATE receipt SET at = now() - interval '4 days' WHERE request LIKE 'fill-%'")
su.execute("SET session_replication_role = replica")      # the old answers were made 4 days ago too
su.execute("UPDATE fact SET at = now() - interval '4 days' WHERE body->>'kind' = 'receipt' AND body->>'request' LIKE 'fill-%'")
su.execute("SET session_replication_role = origin")
su.execute("ALTER TABLE receipt ENABLE ROW LEVEL SECURITY")
C.add("4 with a term of 3 days, those older go in slices", end(K, 1000) == 1000 and end(K, 1000) == 600 and end(K, 1000) == 0 and total() == t0 - 1600, total())
C.add("4 a newer one is kept and found", kept(A, "after-00001") is not None)
C.add("4 one let go by its term is no fault of the check", w.one("SELECT core_receipt_check()") == 0)
C.add("4 unset again, nothing goes", code(OP, "SELECT core_setting_set('answers_keep_days', 'null')") == "done" and end(K) == 0)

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
C.add("7 no term set: no counter goes; nor by a caller who is not the worker", mend(K) == 0 and code(A, "SELECT core_meters_end(1)") == "42501")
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
