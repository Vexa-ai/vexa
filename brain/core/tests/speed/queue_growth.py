"""What one more work item costs, at two sizes of what was done before: a queue with 200 and with 2,000 finished items. One more item is
filed, claimed and finished as a worker does it. Measured: the pages each step reads and the rows of history it adds. The pages must not grow
with what was done before (the second within 1.25 x the first + 50). The outside events are speed/events.py."""
import json
import psycopg
from lib import *

w = World("core_queue_growth_speed"); C = Checks(); J = json.dumps; numbers = {}
ANA = w.person(1, J({"kind": "Person", "name": "ana"}))
c = w.session(ANA)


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
    it, lease = w.su.execute("SELECT item::text, lease::text FROM queue_open WHERE item = %s LIMIT 1", (new,)).fetchone()
    state_old = pages("SELECT * FROM core_queue_state(%s)", (it,), w.su)
    done = pages("SELECT core_done(%s, %s, '{}')", (it, lease))
    numbers["queue_%d" % n] = dict(history_rows=hist, one_more_adds_rows=facts(on_items, (q,)) - hist, claim_pages=claim, done_pages=done,
                                   state_pages_from_facts=state_old)

flat = lambda a, b, k: numbers[b][k] <= 1.25 * numbers[a][k] + 50
Q = ("queue_200", "queue_2000")
for k in ("claim_pages", "done_pages", "state_pages_from_facts"):
    C.add("queue: %s does not grow with finished items (%s at 200, %s at 2,000)" % (k, numbers[Q[0]][k], numbers[Q[1]][k]), flat(*Q, k))
finish("queue_growth", C, "queue 200/2,000 finished: claim %s/%s pages, %s/%s rows of history" % (
    numbers[Q[0]]["claim_pages"], numbers[Q[1]]["claim_pages"], numbers[Q[0]]["history_rows"], numbers[Q[1]]["history_rows"]), numbers,
    "plain SQL as core_app with the caller set, the statements brain-api and the worker send; pages by EXPLAIN (ANALYZE, BUFFERS)")
