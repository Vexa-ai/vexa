"""The runs of automations keep to tables of their own (core/sql/work/runs.sql).
  1 a thousand runs, each queued, taken, held, noted, told and ended, add no row to the records, their links, facts, rights, keys or search;
  2 one event or slot starts one run: queued twice or by eight at once;
  3 the order: an event's before a schedule's, one "order" at a time, two takers never the same run;
  4 a lease: its owner alone ends and gives back; one that ran out is taken again; a run ends once;
  5 what is said: a record is found by its last run alike, whichever way it is kept, by those who may see it and nobody else;
  6 the runs are the worker's: everybody else is refused, and only the operator may read them beside it;
  7 their end: none while no term is set; then only those older, in slices, never one whose event may be read again;
  8 a claim of the generic queue (work/queue.sql) never takes a run.
  9 a person is erased: what the worker did on their records is counted once, and nothing of it stays."""
import json, uuid
import psycopg
from lib import *

w = World("core_runs"); C = Checks(); J = json.dumps
OP = w.person(1, J({"kind": "Person", "name": "olga"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
ANNA, EVE = (w.person(n, J({"kind": "Person", "name": x})) for n, x in ((2, "anna"), (3, "eve")))
w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
Q = w.run(OP, "SELECT id::text FROM core_node_key('worker:queue', %s)", (J({"kind": "Queue"}),))[0][0]; w.link(OP, K, Q, CHANGE)
def automation(name):
    a = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Automation", "name": name}),))[0][0]; w.link(OP, K, a, CHANGE); return a
A, A2 = automation("one"), automation("two"); w.link(OP, ANNA, A, SEE)

def code(who, sql, p=()):
    try: w.run(who, sql, p); return "done"
    except psycopg.Error as e: return e.sqlstate
one = lambda who, sql, *p: w.run(who, sql, p)[0][0]
body = lambda a, trigger, **more: dict({"kind": "Work", "automation": a, "trigger": trigger, "input": {}}, **more)
queue = lambda a, trigger, c=None, **more: w.run(K, "SELECT core_run_queue(%s, %s)", (a, J(body(a, trigger, **more))), c=c)[0][0]
def take(seconds=60, in_order=False, c=None): return (w.run(K, "SELECT item::text, lease::text, body, by::text FROM core_run_claim(%s, %s)", (seconds, in_order), c=c) or [(None,) * 4])[0]
done = lambda item, lease: code(K, "SELECT core_run_done(%s, %s, '{\"ok\": true}')", (item, lease))
said = lambda n, b: one(K, "SELECT core_worker_record(%s, %s)", n, J(b))
def drain():
    n = []
    while (c := take())[0]: done(c[0], c[1]); n.append(c[0])
    return n

# ---- 1 · nothing among the records
TABLES = [r[0] for r in w.rows("SELECT relname FROM pg_class WHERE relkind = 'r' AND relnamespace = 'public'::regnamespace AND relname NOT IN ('run', 'run_note', 'run_kept') ORDER BY 1")]
count = lambda: {t: w.one("SELECT count(*) FROM %s" % t) for t in TABLES}
said(A, {"kind": "run", "state": "done", "items": 1}); before = count()
for n in range(1000):
    queue(A, "fact/%d" % n); i, l, b, by = take()
    said(i, {"kind": "answer", "request_id": str(n), "status": "ok"})
    said(A, {"kind": "cursor", "mapping": "m", "value": n, "item": i}); said(A, {"kind": "run", "state": "done", "items": 1, "item": i}); done(i, l)
after = count(); grew = {t: after[t] - before[t] for t in TABLES if after[t] != before[t]}
C.add("1 a thousand whole runs add no row to any of the %d other tables" % len(TABLES), grew == {}, grew)
C.add("1 they are in their own, each with what it said and its result", w.one("SELECT count(*) FROM run WHERE ended IS NOT NULL AND said->>'item' = id::text AND result = '{\"ok\": true}' AND (SELECT count(*) FROM run_note n WHERE n.run = run.id) = 1") == 1000)
C.add("1 and of what was said one row is kept: the last run, no cursor of a run that ended", w.rows("SELECT slot, body->>'item' FROM run_kept") == [("run", i)], w.rows("SELECT slot FROM run_kept"))

before = count()   # and one that failed, one refused before it was queued, one whose process died, one given back, one that waits
queue(A, "fact/failed"); i, l, b, by = take(); said(i, {"kind": "answer", "request_id": "x", "status": "failed", "reason": "no"})
said(A, {"kind": "run", "state": "failed", "reason": "no", "items": 0, "item": i}); done(i, l); said(A, {"kind": "run", "state": "refused", "reason": "cap", "items": 0})
queue(A, "fact/died"); died = take(1); w.su.execute("UPDATE run SET until = now() - interval '1 second' WHERE id = %s", (died[0],)); again = take(); one(K, "SELECT core_run_release(%s, %s)", again[0], again[1])
queue(A, "fact/waits"); after = count(); grew = {t: after[t] - before[t] for t in TABLES if after[t] != before[t]}
C.add("1 nor does one that failed, was refused, died in its process, was given back or waits", grew == {} and again[0] == died[0], grew)
while (c := take())[0]: done(c[0], c[1])

# ---- 2 · once
C.add("2 the same event again is no new run, waiting or ended", (queue(A, "fact/2000"), queue(A, "fact/2000"), queue(A, "fact/5")) == (True, False, False))
C.add("2 another automation's run of it is", queue(A2, "fact/2000"))
got = w.race([(K, "SELECT 1 WHERE core_run_queue(%s, %s)", (A, J(body(A, "fact/2001"))))] * 8)
C.add("2 eight at once: one", sorted(got) == ["no row"] * 7 + ["ok"], got)
ran = drain(); C.add("2 all of them run once", len(ran) == 3 and len(set(ran)) == 3, ran)

# ---- 3 · the order
queue(A, "every/1h/1"); queue(A, "fact/3000"); queue(A, "daily/2"); queue(A, "fact/3001")
key = lambda t, a=A: w.one("SELECT core_key_id_of(%s, %s)::text", (K, "work:%s/%s" % (a, t)))
got = drain(); C.add("3 events, then schedules, each as queued", got == [key(t) for t in ("fact/3000", "fact/3001", "every/1h/1", "daily/2")], got)
queue(A, "fact/3100", order="k"); o = key("fact/3100"); [queue(A, "fact/%d" % n, order=k) for n, k in ((3101, "k"), (3102, "k"), (3103, "z"))]
a, b, c = (take(in_order=True) for _ in range(3))
C.add("3 in order: the first of an order first, the others of it wait, another order goes beside", (a[0], b[0], c[0]) == (o, key("fact/3103"), None), (a[0], b[0], c[0]))
done(a[0], a[1]); d, e = take(in_order=True), take(in_order=True); done(d[0], d[1]); f = take(in_order=True)
C.add("3 then one after the other", (d[0], e[0], f[0]) == (key("fact/3101"), None, key("fact/3102")), (d[0], e[0], f[0])); done(b[0], b[1]); done(f[0], f[1])
for n in range(40): queue(A, "fact/%d" % (3200 + n))
con = [app_conn(w.db) for _ in range(8)]; got = [[] for _ in con]
def taker(x):
    while (c := take(c=con[x]))[0]: got[x].append(c[0]); w.run(K, "SELECT core_run_done(%s, %s, '{}')", (c[0], c[1]), c=con[x])
ts = [threading.Thread(target=taker, args=(x,)) for x in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]; [x.close() for x in con]
every = sum(got, []); C.add("3 eight takers at once: forty runs, each taken once", len(every) == len(set(every)) == 40, len(every))

# ---- 4 · the lease
queue(A, "fact/4000"); i, l, b, by = take(); wrong = str(uuid.uuid4())
C.add("4 a taken run says what was queued and by whom", b == body(A, "fact/4000") and by == K, (b, by))
C.add("4 it is not taken twice; a wrong lease neither ends nor gives back", take()[0] is None and done(i, wrong) == "23514"
      and one(K, "SELECT core_run_release(%s, %s)", i, wrong) is False)
C.add("4 given back it is taken again at once, by a new lease; the old one is worth nothing", one(K, "SELECT core_run_release(%s, %s)", i, l) is True and (n := take(1))[0] == i and n[1] != l and done(i, l) == "23514")
C.add("4 a run ends once", take()[0] is None and done(i, n[1]) == "done" and done(i, n[1]) == "23514")
queue(A, "fact/4001"); i, l, *_ = take(1); time.sleep(1.1)
C.add("4 one that ran out ends nothing and is taken again", done(i, l) == "23514" and (n := take())[0] == i and done(i, n[1]) == "done")

# ---- 5 · what is said
B1, B2 = automation("fresh"), automation("facts"); w.link(OP, ANNA, B1, SEE); w.link(OP, ANNA, B2, SEE)
SAY = [{"kind": "run", "state": "failed", "items": 0}, {"kind": "run", "state": "done", "items": 3}, {"kind": "run", "state": "done", "items": 0}, {"kind": "note", "text": "a fact"}]
for b in SAY:
    said(B1, b); w.run_owner(K, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'worker')", (B2, J(b)))
find = lambda who, st: {r[0] for r in w.run(who, "SELECT id::text FROM core_find('Automation', NULL, %s, NULL, NULL, NULL, NULL, NULL, false, 100, 1000)", (J({"all": [{"path": "record.facts.run.state", "op": "eq", "value": st}, {"path": "record.facts.run", "op": "exists"}]}),))}
got = [(who, st, find(who, st) & {B1, B2}) for who in (ANNA, EVE) for st in ("done", "failed")]
C.add("5 found by its last run alike, whichever way it is kept", all(len(s) in (0, 2) for _, _, s in got) and got[0][2] == {B1, B2} and got[2][2] == set(), got)
C.add("5 beside a run that had nothing to do the last that had is kept", w.rows("SELECT slot FROM run_kept WHERE node = %s ORDER BY 1", (B1,)) == [("run",), ("run idle",)])
C.add("5 any other record is a fact, as before", w.one("SELECT count(*) FROM fact WHERE node = %s AND source = 'worker'", (B1,)) == 1)

# ---- 6 · whose they are
item = key("fact/5"); none = "00000000-0000-4000-8000-000000000001"
calls = [("SELECT core_run_queue(%s, %s)", (A, J(body(A, "fact/6000")))), ("SELECT * FROM core_run_claim(60, false)", ()), 
         ("SELECT core_run_done(%s, %s, '{}')", (item, none)), ("SELECT core_run_release(%s, %s)", (item, none)), ("SELECT core_runs_end(10)", ())]
got = {(who, q.split("core_run")[1][:8]): code(who, q, p) for who in (OP, ANNA, None) for q, p in calls}
C.add("6 nobody but the worker queues, takes, holds or ends a run; an operator may also let them go, while the worker is down",
      {k: v for k, v in got.items() if k != (OP, "s_end(10")} and set(v for k, v in got.items() if k != (OP, "s_end(10")) == {"42501"} and got[(OP, "s_end(10")] == "done", got)
reads = [("SELECT id FROM core_run_read(%s)", (item,)), ("SELECT id FROM core_runs_of(%s, 10)", (A,))]
C.add("6 the worker and the operator read them, nobody else", [[len(w.run(who, q, p)) for q, p in reads] for who in (K, OP, ANNA, EVE)] == [[1, 10], [1, 10], [0, 0], [0, 0]])
C.add("6 the tables themselves are closed to the application", all(code(who, "SELECT 1 FROM %s" % t) == "42501" for who in (K, OP, ANNA) for t in ("run", "run_kept", "fact_all")))
C.add("6 the worker says nothing of a run of a record it holds no right on", code(K, "SELECT core_worker_record(%s, '{\"kind\": \"run\"}')", (EVE,)) == "42501")

# ---- 7 · their end
rows = lambda: w.one("SELECT count(*) FROM run"); place = said(A, {"kind": "stream_place", "pos": 1}); total = rows()
w.su.execute("UPDATE run SET ended = now() - interval '40 days', at = now() - interval '40 days' WHERE id IN (SELECT id FROM run WHERE ended IS NOT NULL ORDER BY seq LIMIT 300)")
C.add("7 the terms nobody set", [w.one("SELECT core_keep_days(%s)", (k + "_keep_days",)) for k in ("runs", "events", "answers", "meters")] == [2, 2, 2, 2])
w.run(OP, "SELECT core_setting_set('runs_keep_days', 'null')")
C.add("7 the term is null: nothing goes", one(K, "SELECT core_runs_end(100)") == 0 and rows() == total)
C.add("7 the term is a whole number of days", [code(OP, "SELECT core_setting_set('runs_keep_days', %s)", (v,)) for v in ("0", "1.5", '"30"', "-1", "30")] == ["22023"] * 4 + ["done"])
waits = w.one("SELECT id::text FROM run ORDER BY seq LIMIT 1"); w.su.execute("UPDATE run SET ended = NULL WHERE id = %s", (waits,))
C.add("7 at most so many at once, until none is older", [one(K, "SELECT core_runs_end(200)") for _ in range(3)] == [200, 99, 0] and rows() == total - 299)
C.add("7 one that waits stays, however old", w.one("SELECT count(*) FROM run WHERE id = %s", (waits,)) == 1)
code(OP, "SELECT core_setting_set('change_keep_days', '60')")   # the place still holds: the changes since it are kept
w.su.execute("UPDATE run_kept SET since = now() - interval '50 days' WHERE slot = 'stream_place'"); w.su.execute("UPDATE run SET ended = now() - interval '45 days', at = now() - interval '45 days' WHERE id = %s", (waits,))
C.add("7 nor does one go whose event the stream may still give again", one(K, "SELECT core_runs_end(200)") == 0)
said(A, {"kind": "stream_place", "pos": 1}); C.add("7 the same place said again does not count as moved", one(K, "SELECT core_runs_end(200)") == 0)
said(A, {"kind": "stream_place", "pos": 2}); C.add("7 once it moved on, it goes", one(K, "SELECT core_runs_end(200)") == 1)

# ---- 8 · the generic queue is another thing
queue(A, "fact/8000"); queue(A, "every/1h/8")
w.run(K, "SELECT * FROM core_claim(%s, 60)", (Q,))
C.add("8 a claim of the generic queue takes no run", w.one("SELECT count(*) FROM run WHERE ended IS NULL AND lease IS NULL AND body->>'trigger' IN ('fact/8000', 'every/1h/8')") == 2)
drain()

# ---- 9 · a person is erased
ANA = w.person(9712, "ana"); GONE = w.run(ANA, "SELECT core_node_new(%s)::text", (J({"kind": "Automation", "name": "ana's"}),))[0][0]
for n in range(3): w.su.execute("INSERT INTO run (id, automation, by, ended, said) VALUES (core_new_id(), %s, %s, now(), '{\"kind\": \"run\"}')", (GONE, K))
w.su.execute("INSERT INTO run_kept (node, slot, id, body, by, at, since) VALUES (%s, 'run', 1, '{\"kind\": \"run\"}', %s, now(), now()), (%s, 'cursor m', 2, '{\"kind\": \"cursor\"}', %s, now(), now())", (GONE, K, GONE, K))
others = {a["kind"]: a["count"] for a in one(ANA, "SELECT core_erase_self('runs-erase')")["acts_by_others"]}   # by kind, never by whom
C.add("9 the receipt counts what others did on what is erased: each run once, and the cursor", others.get("run") == 3 and others.get("cursor") == 1, others)
C.add("9 and nothing of it stays", w.one("SELECT (SELECT count(*) FROM run WHERE automation = %s) + (SELECT count(*) FROM run_kept WHERE node = %s)", (GONE, GONE)) == 0)

finish("runs", C, "a run is started once and leaves nothing among the records", {}, "core/sql; the worker's own identity")
