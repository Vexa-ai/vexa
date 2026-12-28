"""An event from outside ends events_keep_days after it came, in the facts alone (core/sql/work/events.sql).
  1 past its term one no record names goes; a young one stays; with no term set, or no connections identity known, nothing goes
  2 it stays whole while the stream has not passed it, while a run it started waits or runs, and while that run failed and nobody
    settled it; an item of a generic queue that names it does not hold it
  3 one a record names as its source keeps its head (kind, event id, when, from whom) and loses its body; it is not ended twice
  4 a hook written by anyone but the connections identity never ends, and the owner deletes or changes no other fact"""
import json
from lib import *

w = World("core_events_end"); C = Checks(); J = json.dumps; su = w.su
OP = w.person(1, J({"kind": "Person", "name": "olga"})); su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,)); w.run(None, "SELECT core_worker_ensure()"); K = w.one("SELECT core_worker()::text")
BROKER = w.person(2, J({"kind": "Person", "name": "broker"}))
CONN = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Connection"}),))[0][0]


def event(name, days, by=BROKER):
    i = w.one("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, 'broker:c1', %s) RETURNING id", (CONN, J({"kind": "hook", "event_id": name, "body": {"n": 1}}), by))
    su.execute("SET session_replication_role = replica"); su.execute("UPDATE fact SET at = now() - make_interval(days => %s) WHERE id = %s", (days, i))
    su.execute("SET session_replication_role = origin"); return i


def named(i):
    """a fact written for a record by a step of a run that event i started: the record names it as its source"""
    su.execute("SET session_replication_role = replica")
    su.execute("INSERT INTO fact (node, body, source, by) VALUES (%s, %s, 'core', %s)", (CONN, J({"op": "node.edit", "cause": {"automation": CONN, "rev": 1, "item": CONN, "depth": 1, "event": i}}), K))
    su.execute("SET session_replication_role = origin")


hooks = lambda: {r[0]: r[1] for r in w.rows("SELECT body->>'event_id', body FROM fact WHERE body->>'kind' = 'hook'")}
end = lambda: w.run(K, "SELECT core_events_end(500)")[0][0]
place = lambda ago: su.execute("INSERT INTO run_kept (node, slot, id, body, by, at, since) VALUES (%s, 'stream_place', 1, '{\"kind\": \"stream_place\", \"pos\": 1}', %s, now(), now() - %s::interval) ON CONFLICT (node, slot) DO UPDATE SET since = EXCLUDED.since", (K, K, ago))
broker = lambda who: su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', to_jsonb(%s::text)) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (who,))

event("young", 0); event("old", 5); ran = event("ran", 5); failed = event("failed", 5); queued = event("queued", 5); source = event("source", 5)
person = event("person", 5, by=OP); named(source)
su.execute("INSERT INTO core_setting (key, value) VALUES ('change_keep_days', '10') ON CONFLICT (key) DO UPDATE SET value = '10'")   # a place 6 days old still holds
place("0 days")
C.add("1 no connections identity known: nothing goes", end() == 0 and len(hooks()) == 7)
broker(BROKER); place("6 days")
C.add("2 the stream has not passed them: nothing goes", end() == 0 and len(hooks()) == 7)
place("0 days")
w.run(K, "SELECT core_run_queue(%s, %s::jsonb)", (CONN, J({"kind": "Work", "trigger": "fact/1", "input": {"on": "fact", "node": CONN, "event": ran}})))
w.run(K, "SELECT core_run_queue(%s, %s::jsonb)", (CONN, J({"kind": "Work", "trigger": "fact/2", "input": {"on": "fact", "node": CONN, "event": failed}})))
Q = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Queue"}),))[0][0]; IT = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Work", "input": {"event": queued}}),))[0][0]; w.link(OP, IT, Q, IN)
su.execute("INSERT INTO core_setting (key, value) VALUES ('events_keep_days', 'null') ON CONFLICT (key) DO UPDATE SET value = 'null'"); C.add("1 no term: nothing goes", end() == 0)
su.execute("DELETE FROM core_setting WHERE key = 'events_keep_days'")
h = None
C.add("1 the old one goes, and the one a queue item names; 2 those with open runs stay; 3 the named one keeps its head", end() == 3 and set(h := hooks()) == {"young", "ran", "failed", "source", "person"}
      and h["source"] == {"kind": "hook", "event_id": "source", "ended": True} and h["ran"]["body"] == {"n": 1}, h)
C.add("3 a head is not ended again", end() == 0)
for want in ("done", "failed"):
    r = w.run(K, "SELECT item::text, lease::text FROM core_run_claim(60, false)")[0]
    w.run(K, "SELECT core_run_done(%s, %s, %s::jsonb)", r + ((J({}) if want == "done" else J({"failed": "internal error"})),))
C.add("2 its run ended: it goes; a failed run holds its event whole", end() == 1 and set(hooks()) == {"young", "failed", "source", "person"}, hooks())
fid = w.one("SELECT id::text FROM run WHERE result ? 'failed'")
C.refused("2 only an operator settles a run", lambda: w.run(K, "SELECT core_run_settle(%s)", (fid,)), "settled by an operator")
C.add("2 settled, its event goes", w.run(OP, "SELECT core_run_settle(%s)", (fid,))[0][0] is True and end() == 1 and "failed" not in hooks())
C.add("4 a person's hook never ends", "person" in hooks())
for what, sql in (("another fact", "DELETE FROM fact WHERE node = '%s' AND source = 'core'" % CONN), ("a young event", "DELETE FROM fact WHERE body->>'event_id' = 'young'")):
    C.refused("4 the owner deletes %s" % what, lambda sql=sql: su.execute(sql), "append-only")
C.refused("4 the owner changes an event", lambda: su.execute("UPDATE fact SET body = '{}' WHERE body->>'event_id' = 'young'"), "append-only")   # one that is there: the failed one went once settled
C.add("4 the change stream has no row of a fact that went", w.one("SELECT count(*) FROM change c WHERE NOT EXISTS (SELECT 1 FROM fact f WHERE f.id = c.id)") == 0)
finish("events_end", C, "events from outside end after their term in the facts alone; a named one keeps its head; a failed run holds its event")
