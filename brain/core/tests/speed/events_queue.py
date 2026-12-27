"""What one more costs, at two sizes of what was done before: a queue with 200 and with 2,000 finished items, and a connection with 20
and with 2,000 outside events. One more item is filed, claimed and finished as a worker does it; one more event is written as the
broker writes it, then delivered again. Measured: the pages each step reads, the rows of history (facts) it adds, and the history that
stays behind on the queue's items and on the connection. The pages must not grow with what was done before (the second within
1.25 x the first + 50). The rows kept in tables with an end are counted beside the facts: an event in event_in is let go after its term,
a fact is kept for good. While the facts are still written beside the rows, one more item and one more event each still add their facts
to history; the numbers say how many, and they go to 0 only when the writes leave fact."""
import json
import psycopg
from lib import *

w = World("core_events_queue_speed"); C = Checks(); J = json.dumps; numbers = {}
ANA = w.person(1, J({"kind": "Person", "name": "ana"}))
c = w.session(ANA)
has_rows = w.one("SELECT to_regclass('public.event_in') IS NOT NULL")


def pages(sql, params, c=None):
    """pages read by one statement; c=w.su for a function only the core's own code calls"""
    with As(c or w.app, ANA) as x:
        x.execute("SET LOCAL jit = off")
        p = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params).fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0)


def facts(where, params): return w.one("SELECT count(*) FROM fact f WHERE " + where, params)


def item(q, i):
    r = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Job", "i": i}),)).fetchone()[0]
    c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (r, q))
    return r


def finish_one(q):
    it, lease, _ = c.execute("SELECT item::text, lease::text, until FROM core_claim(%s, 60)", (q,)).fetchone()
    c.execute("SELECT core_done(%s, %s, '{\"ok\":true}')", (it, lease))
    return it


for n in (200, 2000):
    q = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Queue", "n": n}),)).fetchone()[0]
    for i in range(n): item(q, i); finish_one(q)
    w.su.execute("ANALYZE")
    on_items = "f.source = 'queue' AND f.node IN (SELECT k.src FROM link k WHERE k.dst = %s AND k.kind = 5)"
    hist = facts(on_items, (q,))
    new = item(q, n)
    claim = pages("SELECT * FROM core_claim(%s, 60)", (q,))
    it, lease = w.su.execute("SELECT f.node::text, f.body->>'lease' FROM fact f WHERE f.node = %s AND f.source = 'queue' ORDER BY f.id DESC LIMIT 1", (new,)).fetchone()
    state_old = pages("SELECT * FROM core_queue_state(%s)", (it,), w.su)
    state_row = has_rows and pages("SELECT * FROM core_queue_item_state(%s)", (it,), w.su)
    done = pages("SELECT core_done(%s, %s, '{}')", (it, lease))
    numbers["queue_%d" % n] = dict(history_rows=hist, one_more_adds_rows=facts(on_items, (q,)) - hist, claim_pages=claim, done_pages=done,
                                   state_pages_from_facts=state_old, state_pages_from_row=state_row,
                                   item_rows=has_rows and w.one("SELECT count(*) FROM queue_item WHERE item IN (SELECT k.src FROM link k WHERE k.dst = %s AND k.kind = 5)", (q,)))

flat = lambda a, b, k: numbers[b][k] <= 1.25 * numbers[a][k] + 50
conn_node = {}
for n in (20, 2000):
    node = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Connection", "n": n}),)).fetchone()[0]; src = "broker:conn-%d" % n
    hook = lambda e: J({"kind": "hook", "connection": "conn-%d" % n, "event_id": "ev-%06d" % e, "body": {"t": "ping"}})
    for e in range(n): c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(e), src))
    w.su.execute("ANALYZE")
    hist = facts("f.node = %s", (node,))
    write = pages("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(n), src))
    with As(w.app, ANA) as x:                                    # delivered again: refused as already there, and nothing added
        try: x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(n), src)); again = "written"
        except psycopg.errors.UniqueViolation: again = "23505"
    numbers["events_%d" % n] = dict(history_rows=hist, one_more_adds_rows=facts("f.node = %s", (node,)) - hist, write_pages=write, again=again,
                                    history_pages=w.one("SELECT ceil(coalesce(sum(pg_column_size(f.*)), 0) / 8192.0)::int FROM fact f WHERE f.node = %s", (node,)),
                                    event_rows=has_rows and w.one("SELECT count(*) FROM event_in WHERE node = %s", (node,)))
    conn_node[n] = node

# An erase of one record with 20 events, while others hold 200 and then 20,000 events: the pages it reads must not grow with theirs.
# The facts go as the erase deletes them, the append-only trigger lifted for that transaction only, and are put back after.
w.su.execute("""CREATE FUNCTION pg_temp.erase_events(n uuid) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE c bigint; BEGIN DELETE FROM public.fact WHERE node = n AND left(source, 7) = 'broker:'; GET DIAGNOSTICS c = ROW_COUNT; RETURN c; END $$""")
others = c.execute("SELECT core_node_new('{\"kind\":\"Connection\"}')::text").fetchone()[0]; held = 0
for n in (200, 20000):
    gone = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Connection", "erased": n}),)).fetchone()[0]
    for e in range(20): c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'broker:conn-e')", (gone, J({"kind": "hook", "event_id": "e%d-%d" % (n, e)})))
    with As(w.su, ANA) as x:
        x.execute("SET LOCAL session_replication_role = replica")
        x.execute("""INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'hook', 'event_id', 'o-' || g), 'broker:conn-o', %s
                     FROM generate_series(%s::int, %s::int) g""", (others, ANA, held + 1, n)); held = n
    w.su.execute("ANALYZE fact")
    with As(w.su, ANA) as x:
        x.execute("SET LOCAL jit = off"); x.execute("ALTER TABLE fact DISABLE TRIGGER fact_no_change")
        p = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT pg_temp.erase_events(%s)", (gone,)).fetchone()[0][0]["Plan"]
        numbers["erase_%d" % n] = dict(pages=p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0), others_events=n)
        raise psycopg.Rollback()
C.add("an erase of 20 events does not read others' events (%s pages beside 200, %s beside 20,000)" % (numbers["erase_200"]["pages"], numbers["erase_20000"]["pages"]),
      flat("erase_200", "erase_20000", "pages"))

if has_rows:                                                     # the term: switched on here only, by the owner, to show it ends them
    w.su.execute("INSERT INTO core_setting (key, value) VALUES ('events_keep_days', '0') ON CONFLICT (key) DO UPDATE SET value = '0'")
    w.su.execute("UPDATE event_in SET at = at - interval '1 day'")
    w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (ANA,))     # the operator runs the term here, as the worker would
    let_go = sum(w.run(ANA, "SELECT core_events_end(1000)")[0][0] for _ in range(4))
    numbers["term"] = dict(let_go=let_go, events_left=w.one("SELECT count(*) FROM event_in"), facts_left=w.one("SELECT count(*) FROM fact WHERE left(source, 7) = 'broker:'"))
    w.su.execute("DELETE FROM core_setting WHERE key = 'events_keep_days'")
c.close()

Q, E = ("queue_200", "queue_2000"), ("events_20", "events_2000")
for k in ("claim_pages", "done_pages", "state_pages_from_facts"):
    C.add("queue: %s does not grow with finished items (%s at 200, %s at 2,000)" % (k, numbers[Q[0]][k], numbers[Q[1]][k]), flat(*Q, k))
C.add("events: a write does not grow with earlier events (%s at 20, %s at 2,000 pages)" % (numbers[E[0]]["write_pages"], numbers[E[1]]["write_pages"]), flat(*E, "write_pages"))
C.add("events: one delivered again stays one", numbers[E[0]]["again"] == numbers[E[1]]["again"] == "23505")
C.add("queue: the state read from the item's row does not grow (%s at 200, %s at 2,000 pages)" % (numbers[Q[0]]["state_pages_from_row"], numbers[Q[1]]["state_pages_from_row"]),
      bool(has_rows) and flat(*Q, "state_pages_from_row"))
C.add("tables with an end: each event and each item has its row", bool(has_rows) and numbers[E[1]]["event_rows"] == 2001 and numbers[Q[1]]["item_rows"] == 2001)
C.add("the term lets every event go, and only from event_in", bool(has_rows) and numbers["term"]["events_left"] == 0)
finish("events_queue_growth", C, "queue 200/2,000 finished: claim %s/%s pages, %s/%s rows of history; events 20/2,000: write %s/%s pages, %s/%s rows" % (
    numbers[Q[0]]["claim_pages"], numbers[Q[1]]["claim_pages"], numbers[Q[0]]["history_rows"], numbers[Q[1]]["history_rows"],
    numbers[E[0]]["write_pages"], numbers[E[1]]["write_pages"], numbers[E[0]]["history_rows"], numbers[E[1]]["history_rows"]), numbers,
    "plain SQL as core_app with the caller set, the statements brain-api and the worker send; pages by EXPLAIN (ANALYZE, BUFFERS)")
