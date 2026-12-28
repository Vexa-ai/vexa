"""Thirty days of invented work on a short clock: each day every row of the core's own work grows a day older, a day's new work is
written, and one round of upkeep runs. The size of each table watched here levels off: the last ten days hold what the term keeps,
no more. Watched: run (finished runs) and tool_session (agent sessions), the two the worker's own round ends today.
python3 core/tests/work/thirty_days.py"""
import json
from lib import *

w = World("core_thirty_days"); C = Checks(); J = json.dumps; su = w.su
OP = w.person(1, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A = w.person(2, J({"kind": "Person", "name": "anna"})); w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
w.run(OP, "SELECT core_setting_set('runs_keep_days', '2')"); w.run(OP, "SELECT core_setting_set('sessions_keep_days', '3')")
RUNS, SESSIONS, DAYS = 40, 10, 30
TABLES = ("run", "tool_session")


def a_day_passes():
    """every row of the work grows one day older: the clock, made short"""
    su.execute("UPDATE run SET at = at - interval '1 day', ended = ended - interval '1 day'")
    su.execute("UPDATE tool_session SET used_at = used_at - interval '1 day'")


def a_days_work():
    for _ in range(RUNS):
        su.execute("INSERT INTO run (id, automation, body, by, at, ended) VALUES (gen_random_uuid(), %s, '{}', %s, now(), now())", (A, K))
    for _ in range(SESSIONS):
        su.execute("INSERT INTO tool_session (caller, used_at) VALUES (%s, now())", (A,))


def upkeep():
    w.run(K, "SELECT core_runs_end(1000)"); w.run(K, "SELECT core_tool_sessions_end(1000)")


sizes = []
for day in range(DAYS):
    a_day_passes(); a_days_work(); upkeep()
    sizes.append({t: w.one("SELECT count(*) FROM %s" % t) for t in TABLES})

last = sizes[-10:]
for t in TABLES:
    seen = [s[t] for s in last]
    C.add("%s levels off: the last ten days hold the same rows (%s)" % (t, seen), len(set(seen)) == 1, [s[t] for s in sizes])
C.add("run holds no more than its term's work (%d)" % sizes[-1]["run"], sizes[-1]["run"] <= RUNS * 4, sizes[-1])
C.add("tool_session holds no more than its term's work (%d)" % sizes[-1]["tool_session"], sizes[-1]["tool_session"] <= SESSIONS * 5, sizes[-1])
finish("thirty_days", C, "30 days of invented work: %s on the last day" % sizes[-1], {"sizes": sizes})
