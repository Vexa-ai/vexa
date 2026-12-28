"""What the Brain writes for itself ends after its term, and the terms stand in one place (core/sql/operating/settings.sql, late.sql).
  1 as shipped: finished runs, outside events, the change stream, kept answers and day counters 2 days; idle agent sessions 30
  2 an operator sets a term in that one place, and every table with a term reads it from there
  3 a row a day past its term is seen as late in each watched table; a young one is not
  4 one round of upkeep by the worker takes the old runs and sessions, and leaves the young ones
  5 a person may not let others' sessions go; the worker and the operator may"""
import json
import psycopg
from lib import *

w = World("core_terms"); C = Checks(); J = json.dumps; su = w.su
SHIPPED = {"runs_keep_days": 2, "events_keep_days": 2, "change_keep_days": 2, "answers_keep_days": 2, "meters_keep_days": 2, "sessions_keep_days": 30}
term = lambda k: w.one("SELECT core_keep_days(%s)", (k,))

# 1 as shipped
C.add("1 the terms as shipped", {k: term(k) for k in SHIPPED} == SHIPPED, {k: term(k) for k in SHIPPED})

OP = w.person(1, J({"kind": "Person", "name": "operator"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
A = w.person(2, J({"kind": "Person", "name": "anna"})); w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
watched = lambda: {r[0]: r[1] for r in su.execute("SELECT name, days FROM core_table_late()").fetchall()}
late = lambda: sorted(r[0] for r in su.execute("SELECT name FROM core_table_late() WHERE late").fetchall())

# 2 one place
w.run(OP, "SELECT core_setting_set('runs_keep_days', '5')")
C.add("2 an operator's term is read where every table reads it", term("runs_keep_days") == 5 and watched()["run"] == 5, watched())
C.add("2 a person may not set it", w.act(A, "SELECT core_setting_set('runs_keep_days', '9')").startswith("refused"))
w.run(OP, "SELECT core_setting_set('runs_keep_days', '2')")


def put(days):
    """one finished run and one idle session, done with so many days ago"""
    at = "now() - make_interval(days => %d)" % days
    su.execute("INSERT INTO run (id, automation, body, by, at, ended) VALUES (gen_random_uuid(), %%s, '{}', %%s, %s, %s)" % (at, at), (A, K))
    su.execute("INSERT INTO tool_session (caller, used_at) VALUES (%%s, %s)" % at, (A,))


count = lambda: (w.one("SELECT count(*) FROM run"), w.one("SELECT count(*) FROM tool_session"))

# 3 late is seen
put(0)
C.add("3 nothing is late among young rows", late() == [], late())
put(40)
C.add("3 an old run and an old session are seen as late", {"run", "tool_session"} <= set(late()), late())

# 4 one round takes them
w.run(K, "SELECT core_runs_end(100)"); w.run(K, "SELECT core_tool_sessions_end(100)")
C.add("4 one round of upkeep takes them", not {"run", "tool_session"} & set(late()), late())
C.add("4 the young ones stay", count() == (1, 1), count())


# 5 whose the upkeep is
def code(who):
    try: w.run(who, "SELECT core_tool_sessions_end(1)"); return "done"
    except psycopg.Error as e: return e.sqlstate


C.add("5 a person lets no sessions go; the worker and the operator may", (code(A), code(K), code(OP)) == ("42501", "done", "done"), (code(A), code(K), code(OP)))
finish("terms", C, "what the Brain writes for itself ends after its term, set in one place")
