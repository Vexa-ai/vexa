"""Outside events and queue items in their own tables (core/sql/work/events.sql), as written beside their facts.
An event delivered twice stays one, also when both copies arrive at once, and has one row. A lease of a worker that died is given again
after it runs out and never to two at once; the item's row follows the newest lease and the result. The fill copies what was written
before while writers go on, and the checks then find nothing. A deleted fact or record takes its row. The application cannot read the
tables, and the fill and the term are refused to anyone but the worker or an operator."""
import json, threading, time
import psycopg
from lib import *

w = World("core_events_queue"); C = Checks(); J = json.dumps
ANA = w.person(1, J({"kind": "Person", "name": "ana"})); BEN = w.person(2, J({"kind": "Person", "name": "ben"}))
w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (ANA,))
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (J(body),))[0][0]
hook = lambda e: J({"kind": "hook", "connection": "c1", "event_id": e, "body": {"n": 1}})
CONN = new(ANA, {"kind": "Connection"})
HOOK = "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'broker:c1')"

# ---- an event delivered twice
out = w.race([(ANA, HOOK, (CONN, hook("e-1"))), (ANA, HOOK, (CONN, hook("e-1")))])
C.add("two copies of one event at once: one written, one refused as already there", sorted(o[:9] for o in out) == ["duplicate", "ok"], out)
C.add("the event has one row", w.one("SELECT count(*) FROM event_in WHERE connection = 'c1' AND event_id = 'e-1'") == 1)
C.add("delivered again later: refused, still one row",
      w.act(ANA, HOOK, (CONN, hook("e-1"))).startswith("refused: duplicate") and w.one("SELECT count(*) FROM event_in WHERE event_id = 'e-1'") == 1)

# ---- a lease of a worker that died
Q = new(ANA, {"kind": "Queue"}); IT = new(ANA, {"kind": "Job"}); w.link(ANA, IT, Q, IN)
out = w.race([(ANA, "SELECT * FROM core_claim(%s, 1)", (Q,)), (ANA, "SELECT * FROM core_claim(%s, 1)", (Q,))])
C.add("two claims at once: one gets the item", sorted(out) == ["no row", "ok"], out)
first = w.one("SELECT lease::text FROM queue_item WHERE item = %s", (IT,))
C.add("not given again while the lease lives", w.run(ANA, "SELECT * FROM core_claim(%s, 60)", (Q,)) == [])
time.sleep(1.2)
again = w.run(ANA, "SELECT item::text, lease::text FROM core_claim(%s, 60)", (Q,))
C.add("given again after the lease ran out", len(again) == 1 and again[0][0] == IT, again)
C.add("the row holds the newest lease", w.one("SELECT lease::text FROM queue_item WHERE item = %s", (IT,)) == again[0][1] != first)
C.add("the dead lease cannot finish it", w.act(ANA, "SELECT core_done(%s, %s, '{}')", (IT, first)).startswith("refused"))
w.run(ANA, "SELECT core_done(%s, %s, '{\"r\":1}')", (IT, again[0][1]))
C.add("the result is on the row", w.rows("SELECT done_id IS NOT NULL, result FROM queue_item WHERE item = %s", (IT,)) == [(True, {"r": 1})])
C.add("the row's state is the facts' state", w.rows("SELECT * FROM core_queue_item_state(%s)", (IT,)) == w.rows("SELECT * FROM core_queue_state(%s)", (IT,)))

# ---- the fill, racing with writers
with w.su.transaction():                                                # records enough for several of the fill's batches
    w.su.execute("SET LOCAL session_replication_role = replica")
    w.su.execute("INSERT INTO node (id, body, by) SELECT core_new_id(), '{\"kind\":\"Note\"}', %s FROM generate_series(1, 8000)", (ANA,))
for i in range(300): w.run(ANA, HOOK, (CONN, hook("old-%d" % i)))
items = [new(ANA, {"kind": "Job", "i": i}) for i in range(60)]
for it in items: w.link(ANA, it, Q, IN)
for _ in range(30):
    it, lease, _u = w.run(ANA, "SELECT * FROM core_claim(%s, 60)", (Q,))[0]; w.run(ANA, "SELECT core_done(%s, %s, '{}')", (it, lease))
w.su.execute("DELETE FROM event_in; DELETE FROM queue_item")                          # as a brain before the step: nothing copied yet
w.su.execute("DELETE FROM core_setting WHERE key = 'events_fill'")
C.add("before the fill the checks ask nothing of what it has not reached", w.one("SELECT core_event_in_check() + core_queue_item_check()") == 0)
stop = threading.Event(); wrote = [0]
def writer():
    c = w.session(ANA)
    while not stop.is_set():
        c.execute(HOOK, (CONN, hook("new-%d" % wrote[0])))
        r = c.execute("SELECT * FROM core_claim(%s, 60)", (Q,)).fetchone()
        if r: c.execute("SELECT core_done(%s, %s, '{}')", (r[0], r[1]))
        wrote[0] += 1
    c.close()
t = threading.Thread(target=writer); t.start(); calls = 0
while not wrote[0]: time.sleep(0.01)
while not w.one("SELECT count(*) FROM core_setting WHERE key = 'events_fill' AND value->>'done' = 'true'"):
    w.run(ANA, "SELECT core_events_fill_more(0)"); calls += 1; time.sleep(0.02)
stop.set(); t.join()
C.add("the fill ends (%d calls, %d writes beside it)" % (calls, wrote[0]), wrote[0] > 0)
C.add("after a fill that raced with writes, event_in agrees with the facts", w.one("SELECT core_event_in_check()") == 0, w.rows("SELECT * FROM core_event_in_diff() LIMIT 3"))
C.add("and queue_item too", w.one("SELECT core_queue_item_check()") == 0, w.rows("SELECT * FROM core_queue_item_diff() LIMIT 3"))
w.su.execute("DELETE FROM queue_item WHERE item = %s", (IT,)); w.su.execute("UPDATE event_in SET body = '{}' WHERE event_id = 'e-1'")
C.add("a check finds a row gone and a row changed", w.one("SELECT core_event_in_check() + core_queue_item_check()") == 2)
with As(w.su, ANA) as x: x.execute("SELECT core_event_in_repair(), core_queue_item_repair()")
C.add("and the repair mends them", w.one("SELECT core_event_in_check() + core_queue_item_check()") == 0)

# ---- a fact or a record that goes takes its row
def erase_facts(where, params=None):
    """facts deleted as the erase deletes them: the append-only trigger lifted for that transaction only"""
    with w.su.transaction():
        w.su.execute("ALTER TABLE fact DISABLE TRIGGER fact_no_change"); w.su.execute("DELETE FROM fact WHERE " + where, params)
        w.su.execute("ALTER TABLE fact ENABLE TRIGGER fact_no_change")
erase_facts("source = 'broker:c1' AND body->>'event_id' = 'old-7'")
C.add("a deleted event fact takes its row", w.one("SELECT count(*) FROM event_in WHERE event_id = 'old-7'") == 0)
erase_facts("node = %s AND source = 'queue' AND body->>'op' = 'done'", (IT,))
C.add("a deleted result: the row is read again from what is left", w.one("SELECT done_id FROM queue_item WHERE item = %s", (IT,)) is None)
w.su.execute("INSERT INTO event_in SELECT * FROM core_event_in_of(ARRAY[%s]::uuid[]) ON CONFLICT DO NOTHING", (CONN,))   # a row the fill copied late
with w.su.transaction():
    w.su.execute("SET LOCAL session_replication_role = replica")       # the record's facts and links go without their triggers
    w.su.execute("DELETE FROM fact WHERE node = %s", (CONN,)); w.su.execute("DELETE FROM link WHERE src = %s OR dst = %s", (CONN, CONN))
C.add("(its rows are still there before the record goes)", w.one("SELECT count(*) FROM event_in WHERE node = %s", (CONN,)) > 0)
w.su.execute("DELETE FROM node WHERE id = %s", (CONN,))
C.add("a deleted record takes its rows", w.one("SELECT count(*) FROM event_in WHERE node = %s", (CONN,)) == 0)

# ---- a second fact of one event on another record: no row until the check finds it, then the repair adds it
OTHER = new(ANA, {"kind": "Connection"}); w.run(ANA, HOOK, (OTHER, hook("twin")))
w.run(ANA, HOOK, (new(ANA, {"kind": "Connection"}), hook("twin")))                       # a second fact of it, on a third record
erase_facts("node = %s AND body->>'event_id' = 'twin'", (OTHER,))
C.add("the row goes with its fact, and nothing else is read for it", w.one("SELECT count(*) FROM event_in WHERE event_id = 'twin'") == 0)
C.add("the check finds the second fact without a row", w.rows("SELECT what FROM core_event_in_diff() WHERE event_id = 'twin'") == [("missing",)])
with As(w.su, ANA) as x: x.execute("SELECT core_event_in_repair()")
C.add("and the repair gives it its row", w.one("SELECT count(*) FROM event_in WHERE event_id = 'twin'") == 1 and w.one("SELECT core_event_in_check()") == 0)

# ---- once the brain knows its connections identity, only its facts count
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', to_jsonb(%s::text)) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (BEN,))
BCONN = new(BEN, {"kind": "Connection"}); ACONN = new(ANA, {"kind": "Connection"})
w.run(ANA, HOOK, (ACONN, hook("taken")))
C.add("a hook fact by anybody else takes no row", w.one("SELECT count(*) FROM event_in WHERE event_id = 'taken'") == 0)
w.run(BEN, HOOK, (BCONN, hook("taken")))
C.add("the connections identity's fact of the same event gets it", w.rows("SELECT by::text FROM event_in WHERE event_id = 'taken'") == [(BEN,)])
C.add("and the check agrees on it", w.rows("SELECT * FROM core_event_in_diff() WHERE event_id = 'taken'") == [])
C.add("rows written by others before the identity was known count as extra", w.one("SELECT count(*) FROM core_event_in_diff() WHERE what <> 'extra'") == 0
      and w.one("SELECT count(*) FROM core_event_in_diff()") == w.one("SELECT count(*) FROM event_in WHERE by <> %s", (BEN,)))
w.su.execute("UPDATE core_setting SET value = 'null' WHERE key = 'broker_identity'")

# ---- the fill holds the records of its batch: an erase waits for it
w.su.execute("UPDATE core_setting SET value = jsonb_build_object('after', (SELECT id FROM node WHERE id < %s ORDER BY id DESC LIMIT 1)) WHERE key = 'events_fill'", (ACONN,))
f = app_conn(w.db); f.autocommit = False; f.execute("SELECT set_config('core.caller', %s, true)", (ANA,)); f.execute("SELECT core_events_fill_more(0)")
waited, _ = [None], None
def gone():
    with As(w.su, ANA) as x: x.execute("SET LOCAL session_replication_role = replica"); x.execute("SET LOCAL lock_timeout = '300ms'"); x.execute("DELETE FROM node WHERE id = %s", (ACONN,))
try: gone(); waited[0] = False
except psycopg.errors.LockNotAvailable: waited[0] = True
f.rollback(); f.close()
C.add("a record in the fill's batch cannot go while the fill copies it", waited[0])

# ---- who sees
for t in ("event_in", "queue_item"):
    C.add("the application cannot read %s" % t, w.act(BEN, "SELECT * FROM %s" % t).startswith("refused: permission denied"))
    C.add("nor read it as the operator", w.act(ANA, "SELECT * FROM %s" % t).startswith("refused: permission denied"))
C.add("the fill is refused to a person", w.act(BEN, "SELECT core_events_fill_more(5)").startswith("refused"))
C.add("so is the term", w.act(BEN, "SELECT core_events_end(10)").startswith("refused"))
C.add("the term unset lets nothing go", w.run(ANA, "SELECT core_events_end(1000)")[0][0] == 0)
C.add("the checks and repairs are not the application's", w.act(BEN, "SELECT core_event_in_check()").startswith("refused: permission denied"))
finish("events_queue", C, "outside events once, leases given again after they end, the fill raced with writes and checked clean")
