"""A person's list of a kind costs the same however many records of that kind other people have. Person A holds 50 notes (and a second
person, A2, 600, enough that a sorted list walks the order instead of sorting); the others hold 200 notes, then 2,000, with dates and write
times among A's. Each list is read as A: sorted by a listed field, by the last write, and a find bounded on the listed field. Pages read
by EXPLAIN (ANALYZE, BUFFERS) and the calls one page of 50 takes; the second run within 1.25 x the first + 50 pages, the margin of
plan_budget.py, and the same number of calls."""
import json
from lib import *

J = json.dumps
w = World("core_others_kind"); C = Checks()
OP = w.person(9600, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
A, A2 = w.person(9601, J({"kind": "Person", "name": "a"})), w.person(9602, J({"kind": "Person", "name": "a2"}))
OTHERS = [w.person(9610 + i, J({"kind": "Person", "name": "other %d" % i})) for i in range(10)]
w.run(OP, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["due"]}),))

def notes(who, lo, n):
    """n notes of who, due one every 7 minutes from i = lo, so that everybody's dates lie among everybody else's"""
    w.run(who, """WITH n AS (SELECT core_node_new(json_build_object('kind', 'Note', 'i', i,
                     'due', to_char(timestamptz '2026-01-01' + i * interval '7 minutes', 'YYYY-MM-DD"T"HH24:MI:SS"Z"'))::text) FROM generate_series(%s::int, %s::int) i)
                  SELECT count(*) FROM n""", (lo, lo + n - 1))

def settle():
    for _ in range(400):
        w.run(None, "SELECT queued FROM core_search_drain(500, 2000)")
        if w.one("SELECT count(*) FROM search_pending") == 0 and w.one("SELECT NOT EXISTS (SELECT 1 FROM sort_kind WHERE NOT done)"): break
    w.su.execute("VACUUM ANALYZE")

SORTED = "SELECT * FROM core_find_sorted('Note', NULL, %s::jsonb, NULL, NULL, NULL, false, %s, NULL, NULL, NULL, NULL, false, 51, 5000)"
FIND = "SELECT * FROM core_find('Note', NULL, %s::jsonb, NULL, NULL, NULL, false, %s, false, %s, 5000)"
BOUND = J({"all": [{"path": "record.due", "op": "ge", "value": "2026-01-01T00:00:00Z"}]})

def pages(who, sql, p):
    with As(w.app, who) as c:
        c.execute("SET LOCAL jit = off")
        plan = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, p).fetchone()[0][0]["Plan"]
    return plan.get("Shared Hit Blocks", 0) + plan.get("Shared Read Blocks", 0)

def find_page(who, cond):
    """the calls core_find takes for one page of 50, read on from each place where it stopped, as the API does; and their pages"""
    calls, got, below, total = 0, [], None, 0
    while len(got) < 51 and calls < 100:
        calls += 1; total += pages(who, FIND, (cond, below, 51 - len(got)))
        rows = w.run(who, FIND, (cond, below, 51 - len(got)))
        got += [r[0] for r in rows if r[0] is not None]
        if not rows or rows[-1][0] is not None: break
        below = rows[-1][1]
    return total, calls, got

def answers(who):
    return {"field": [r[0] for r in w.run(who, SORTED, (None, "due"))], "write": [r[0] for r in w.run(who, SORTED, (None, None))],
            "bound": find_page(who, BOUND)[2]}

def measure(who):
    return {"by a listed field": (pages(who, SORTED, (None, "due")), 1), "by the last write": (pages(who, SORTED, (None, None)), 1),
            "a find bounded on the field": find_page(who, BOUND)[:2]}

notes(A, 0, 50); notes(A2, 50, 600)
for k, o in enumerate(OTHERS): notes(o, 1000 + 20 * k, 20)          # 200 of the others, newer than A's and dated among them
settle(); small = {who: measure(p) for who, p in (("A", A), ("A2", A2))}; seen = {who: answers(p) for who, p in (("A", A), ("A2", A2))}
for k, o in enumerate(OTHERS): notes(o, 2000 + 180 * k, 180)        # 2,000 of them
settle(); large = {who: measure(p) for who, p in (("A", A), ("A2", A2))}
for who in small:
    for name, (p1, c1) in small[who].items():
        p2, c2 = large[who][name]
        C.add("%s, %s: pages do not grow with the others' records (200 -> 2,000)" % (who, name), p2 <= 1.25 * p1 + 50, "%d -> %d pages" % (p1, p2))
        C.add("%s, %s: calls for one page do not grow" % (who, name), c2 <= c1, "%d -> %d calls" % (c1, c2))
C.add("A sees its own 50 notes and nobody else's, in every list", all(len(v) == 50 for v in seen["A"].values()), {k: len(v) for k, v in seen["A"].items()})
C.add("the answers to A do not change when the others write more", answers(A) == seen["A"])
su_close = (w.su.close(), w.app.close())
nums = {who: {name: {"pages": [small[who][name][0], large[who][name][0]], "calls": [small[who][name][1], large[who][name][1]]} for name in small[who]}
        for who in small}
finish("others_kind", C, "a kind's list as one person, others at 200 and 2,000: " +
       "; ".join("%s %s %d -> %d pages" % (who, name, v["pages"][0], v["pages"][1]) for who, d in nums.items() for name, v in d.items()),
       nums, "10 other people; their records newer than A's and dated among them; EXPLAIN as core_app, jit off")
