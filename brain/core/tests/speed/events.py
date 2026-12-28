"""What one more outside event costs, at two sizes of what came before: a connection with 20 and with 2,000 outside events. One more
event is written as the broker writes it, then delivered again (the queue is speed/queue_growth.py). Measured: the pages each step reads, the rows of history (facts) it adds, and the history that
stays behind on the connection. The pages must not grow with what was done before (the second within
1.25 x the first + 50). An outside event lives in the facts alone and ends after its term (work/events.sql): one turn of the end reads
the events past their term, never the young ones, so its pages do not grow with them either."""
import json
import psycopg
from lib import *

w = World("core_events_queue_speed"); C = Checks(); J = json.dumps; numbers = {}
ANA = w.person(1, J({"kind": "Person", "name": "ana"}))
c = w.session(ANA)


def pages(sql, params, c=None):
    """pages read by one statement; c=w.su for a function only the core's own code calls"""
    with As(c or w.app, ANA) as x:
        x.execute("SET LOCAL jit = off")
        p = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, params).fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0)


def facts(where, params): return w.one("SELECT count(*) FROM fact f WHERE " + where, params)


flat = lambda a, b, k: numbers[b][k] <= 1.25 * numbers[a][k] + 50
conn_node = {}
for n in (20, 2000):
    node = c.execute("SELECT core_node_new(%s)::text", (J({"kind": "Connection", "n": n}),)).fetchone()[0]; src = "broker:conn-%d" % n
    hook = lambda e: J({"kind": "hook", "connection": "conn-%d" % n, "event_id": "ev-%06d" % e, "body": {"t": "ping"}})
    for e in range(n): c.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(e), src))
    w.su.execute("ANALYZE")
    hist = facts("f.node = %s", (node,))
    # the session is warmed by one write first: the first statement of a session also reads the catalog into its caches, which no
    # history changes (seen: 487 pages cold beside 20 events, 86 warm beside 2,000); the second write is the one measured
    pages("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(n), src))
    hist = facts("f.node = %s", (node,))
    write = pages("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(n + 1), src))
    with As(w.app, ANA) as x:                                    # delivered again: refused as already there, and nothing added
        try: x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, %s)", (node, hook(n + 1), src)); again = "written"
        except psycopg.errors.UniqueViolation: again = "23505"
    numbers["events_%d" % n] = dict(history_rows=hist, one_more_adds_rows=facts("f.node = %s", (node,)) - hist, write_pages=write, again=again,
                                    history_pages=w.one("SELECT ceil(coalesce(sum(pg_column_size(f.*)), 0) / 8192.0)::int FROM fact f WHERE f.node = %s", (node,)))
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

# The term: switched on here only, by the owner. ANA is the connections identity; OP, the operator, runs the end as the worker would
# (the connections identity is never an operator: core_broker_ok).
OP = w.person(2, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('broker_identity', to_jsonb(%s::text)) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (ANA,))
# the worker's place stands at the stream's mark and moved after every event: the stream has passed them all
w.su.execute("INSERT INTO run_kept (node, slot, id, body, by, at, since) VALUES (%s, 'stream_place', 1, jsonb_build_object('kind', 'stream_place', 'pos', core_change_mark()), %s, now(), now() + interval '2 hours')", (ANA, ANA))
# One turn of the end while every event is young, beside 20 and beside 20,000 of them: the session is warmed by one call first, then the
# second call is measured, its pages and the rows of fact it reads (this transaction's own counts). A second connections identity, BRK,
# writes them, so ANA's events above do not count. Then the same, in this base, with the index fact_event_at dropped: it must go red.
BRK = w.person(3, J({"kind": "Person", "name": "broker"}))
w.su.execute("UPDATE core_setting SET value = to_jsonb(%s::text) WHERE key = 'broker_identity'", (BRK,))
ynode = w.run(BRK, "SELECT core_node_new('{\"kind\":\"Connection\",\"young\":true}')::text")[0][0]
FETCHED = "SELECT coalesce(seq_tup_read, 0) + coalesce(idx_tup_fetch, 0) FROM pg_stat_xact_user_tables WHERE relid = 'public.fact'::regclass"


def end_cost(x):
    """-> (pages, rows of fact read) of one turn of the end in x, an act as the operator, after one call that warms the session"""
    x.execute("SET LOCAL jit = off"); x.execute("SELECT core_events_end(100)")
    before = x.execute(FETCHED).fetchone()[0]
    p = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT core_events_end(100)").fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0), x.execute(FETCHED).fetchone()[0] - before


def young(upto):
    """BRK's young events brought to `upto`: the first 20 as the broker writes them, the rest past the triggers"""
    have = facts("f.by = %s AND left(f.source, 7) = 'broker:'", (BRK,))
    if have < 20:
        for e in range(have, 20): w.run(BRK, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'broker:conn-y')", (ynode, J({"kind": "hook", "event_id": "y-%d" % e})))
    elif upto > have:
        with As(w.su, BRK) as x:
            x.execute("SET LOCAL session_replication_role = replica")
            x.execute("""INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', 'hook', 'event_id', 'y-' || g), 'broker:conn-y', %s
                         FROM generate_series(%s::int, %s::int) g""", (ynode, BRK, have, upto - 1))
    w.su.execute("ANALYZE fact")


def turn():
    with As(w.session(OP), OP) as x:
        return end_cost(x)


young(20); end20 = turn()
young(20000); end20k = turn()
holds_young = lambda small, large: large[1] == 0 and small[1] == 0 and large[0] <= small[0] + 5
w.su.execute("BEGIN"); w.su.execute("DROP INDEX fact_event_at"); w.su.execute("SET LOCAL ROLE core_app")
w.su.execute("SELECT set_config('core.caller', %s, true)", (OP,)); bare = end_cost(w.su); w.su.execute("ROLLBACK")
numbers["end_young"] = dict(at_20=end20, at_20000=end20k, without_index=bare)
w.su.execute("UPDATE core_setting SET value = to_jsonb(%s::text) WHERE key = 'broker_identity'", (ANA,))
w.su.execute("INSERT INTO core_setting (key, value) VALUES ('events_keep_days', '1') ON CONFLICT (key) DO UPDATE SET value = '1'")
w.su.execute("SET session_replication_role = replica"); w.su.execute("UPDATE fact SET at = at - interval '2 days' WHERE left(source, 7) = 'broker:'"); w.su.execute("SET session_replication_role = origin")
let_go = sum(w.run(OP, "SELECT core_events_end(1000)")[0][0] for _ in range(30))
numbers["term"] = dict(let_go=let_go, facts_left=facts("left(f.source, 7) = 'broker:' AND f.by = %s", (ANA,)))
w.su.execute("DELETE FROM core_setting WHERE key IN ('events_keep_days', 'broker_identity')")
C.add("the end reads none of the young events, and its pages differ by 5 at most beside 20 and 20,000 (pages, rows read: %s, %s)" % (end20, end20k),
      holds_young(end20, end20k))
C.add("...and goes red without the index fact_event_at (%s)" % (bare,), not holds_young(end20, bare))
C.add("past its term every event no record names goes, a thousand a turn at most", let_go > 0 and numbers["term"]["facts_left"] == 0, numbers["term"])
c.close()

E = ("events_20", "events_2000")
C.add("events: a write does not grow with earlier events (%s at 20, %s at 2,000 pages)" % (numbers[E[0]]["write_pages"], numbers[E[1]]["write_pages"]), flat(*E, "write_pages"))
C.add("events: one delivered again stays one", numbers[E[0]]["again"] == numbers[E[1]]["again"] == "23505")
finish("events_growth", C, "events 20/2,000: write %s/%s pages, %s/%s rows" % (
    numbers[E[0]]["write_pages"], numbers[E[1]]["write_pages"], numbers[E[0]]["history_rows"], numbers[E[1]]["history_rows"]), numbers,
    "plain SQL as core_app with the caller set, the statements brain-api and the worker send; pages by EXPLAIN (ANALYZE, BUFFERS)")
