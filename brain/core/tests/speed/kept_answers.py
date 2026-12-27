"""What a write through a tool leaves in the history, at 200 and at 2,000 writes of one person. Each write is what brain-api does for
one: a record made, the answer kept for a resend (core_receipt), and two uses of the person's limits counted on the operator's Budget
node, the node count and the day's writes (api/records/budget.py). The history of the person is the facts on their own node and on
their Budget node; the records they made are not counted, they are knowledge, nor are the records of the links to them, which are the
history of rights. It must not grow with the number of writes (the second
within 1.25 x the first + 50, rows and pages), and one more write adds nothing to it. The answer kept is still read back, by the same
number of pages at both sizes."""
import json, time
from lib import *

w = World("core_kept_answers"); C = Checks(); J = json.dumps; numbers = {}
OP = w.person(1, J({"kind": "Person", "name": "olga"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s)", (OP,))
w.mk(OP, "INSERT INTO node (id, body) VALUES (%s, 'all')", (ALL,))
DAY = "writes:" + time.strftime("%Y-%m-%d", time.gmtime())
H = "a" * 64

def person(n, name):
    """a person and the Budget node the operator keeps for them, with both limits declared and the person let see it"""
    p = w.person(n, J({"kind": "Person", "name": name}))
    b = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Budget", "of": name}),))[0][0]; w.link(OP, p, b, SEE)
    for k in ("nodes", DAY): w.run(OP, "INSERT INTO fact (node, body, source) VALUES (%s, %s, 'signin')", (b, J({"meter": k, "limit": 10 ** 12})))
    return p, b

NOT_LINKS = " AND coalesce(f.body->>'op', '') NOT LIKE 'link.%%'"

def write(p, b, i, c):
    """one write through a tool -> the record it made"""
    with As(c, p) as x:
        r = x.execute("SELECT core_node_new(%s)::text", (J({"kind": "Note", "i": i}),)).fetchone()[0]
        x.execute("SELECT core_receipt(%s, %s, %s::jsonb)", ("call-%s-%06d:1" % (p[:8], i), H, J([{"id": r, "rev": 1}])))
        x.execute("SELECT set_config('core.caller', %s, true)", (OP,))       # usage is written as the operator (budget.budget)
        for k in ("nodes", DAY): x.execute("INSERT INTO fact (node, body, source) VALUES (%s, %s, 'meter')", (b, J({"meter": k, "use": 1})))
    return r

def history(p, b):
    """(rows, pages) of the person's history: the facts on their node and on their Budget node, but the records of links"""
    return w.su.execute("SELECT count(*), ceil(coalesce(sum(pg_column_size(f.*)), 0) / 8192.0)::int FROM fact f WHERE f.node IN (%s, %s)" + NOT_LINKS, (p, b)).fetchone()

def read_pages(p, rid):
    """pages read to answer a resend from what was kept"""
    with As(w.app, p) as x:
        x.execute("SET LOCAL jit = off")
        plan = x.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT core_receipt_of(%s)", (rid,)).fetchone()[0][0]["Plan"]
        kept = x.execute("SELECT core_receipt_of(%s)", (rid,)).fetchone()[0]
    return plan.get("Shared Hit Blocks", 0) + plan.get("Shared Read Blocks", 0), kept

c = w.session(OP)
for n, name in ((200, "small"), (2000, "large")):
    p, b = person(10 + n, name)
    made = [write(p, b, i, c) for i in range(n)]
    w.su.execute("ANALYZE fact")
    rows, pages = history(p, b)
    count = "SELECT count(*) FROM fact f WHERE f.node <> ALL (%s::uuid[])" + NOT_LINKS
    before = w.one(count, (made,))
    r = write(p, b, n, c); made.append(r)
    added = w.one(count, (made,)) - before
    pr, kept = read_pages(p, "call-%s-%06d:1" % (p[:8], 0))
    numbers[n] = dict(history_rows=rows, history_pages=pages, one_write_adds_rows=added, resend_pages=pr)
    C.add("%d: the first answer is still given back" % n, kept == {"ops": H, "answer": [{"id": kept and kept["answer"][0]["id"], "rev": 1}]}, kept)
c.close()

s, l = numbers[200], numbers[2000]
grows = lambda k: l[k] <= 1.25 * s[k] + 50
C.add("the person's history in rows does not grow with their writes (%d at 200, %d at 2,000)" % (s["history_rows"], l["history_rows"]), grows("history_rows"))
C.add("nor in pages (%d at 200, %d at 2,000)" % (s["history_pages"], l["history_pages"]), grows("history_pages"))
C.add("one more write adds no row to the history but its own record's (%d at 200, %d at 2,000)" % (s["one_write_adds_rows"], l["one_write_adds_rows"]),
      s["one_write_adds_rows"] == 0 and l["one_write_adds_rows"] == 0)
C.add("a resend is answered from the same number of pages (%d at 200, %d at 2,000)" % (s["resend_pages"], l["resend_pages"]), grows("resend_pages"))
finish("kept_answers_growth", C, "history of a person at 200 and 2,000 writes: %d and %d rows, %d and %d pages; one write adds %d" %
       (s["history_rows"], l["history_rows"], s["history_pages"], l["history_pages"], l["one_write_adds_rows"]), numbers,
       "plain SQL as core_app with the caller set, the statements brain-api sends for one write; pages of history are the facts' bytes / 8 kB")
