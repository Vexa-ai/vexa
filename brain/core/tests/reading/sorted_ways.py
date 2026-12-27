"""A list in the order of the last write, or of a field the kind's Type lists: read from its front or sorted whole, the answer is one.
Every page of every list is compared with sorted_whole.sql, which reads the caller's whole set, judges every record and sorts.
  1 callers who reach much, little, nothing, whose grants have ended, who have ended; both directions; whole, in a collection, held by a group;
    with a condition; before the field's index is filled and after;
  2 a list with too much to sort is answered from its front; only one that neither way can answer is refused, never cut short;
  3 the front of the order is read by its index."""
import json, os, random, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

w = World("core_sorted_ways"); C = Checks(); J = json.dumps; rnd = random.Random(4)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sorted_whole.sql")) as f: whole = f.read()
w.su.execute("SET ROLE core_owner"); w.su.execute(whole); w.su.execute("GRANT EXECUTE ON FUNCTION sorted_whole TO core_app"); w.su.execute("RESET ROLE")
OP, MUCH, LITTLE, NONE, PAST, GONE = (w.person(9800 + i, J({"kind": "Person", "name": n})) for i, n in enumerate(("operator", "much", "little", "none", "past", "gone")))
w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
new = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0]
long = "a" * 260
VALS = ["2026-11-01T10:00:00Z", "2026-11-01T12:00:00+02:00", "2026-11-01T10:00:00.5Z", "2025-01-01T00:00:00-05:30", 1000, 1e3, 0, -5, 1762000000.5, "soon", "", "\u00e9t\u00e9", "Zed", "zed",
        long + "1", long + "2", long, "2026-13-01T00:00:00Z", None, "absent", True, {"at": 1}, [1]]
def note(i):
    v = VALS[i % len(VALS)] if i % 3 else "2026-%02d-%02dT%02d:00:00Z" % (1 + i % 12, 1 + i % 28, i % 24)
    b = {"kind": "Note", "n": i % 4, "due": v}
    if v == "absent": del b["due"]
    return '{"kind": "Note", "n": 1, "due": 1e3}' if i % 97 == 0 else J(b)
team, box = new(OP, {"kind": "Group", "name": "team"}), new(MUCH, {"kind": "Collection", "name": "box"})
w.link(OP, OP, team, MEMBER); w.join(OP, MUCH, team)
own = [new(OP if i % 5 == 0 else MUCH, note(i)) for i in range(1500)]                    # one in five is not for MUCH
for n in own[1::25]: w.link(MUCH, n, box, IN)
for n in own[0::50]: w.link(OP, team, n, SEE)
for n in own[1::75]: w.link(MUCH, LITTLE, n, SEE)
w.must(MUCH, "INSERT INTO link (src, dst, kind, until) SELECT %s, d, 2, now() + interval '2 seconds' FROM unnest(%s::uuid[]) d", (PAST, [n for i, n in enumerate(own) if i % 5][:700]))
w.must(MUCH, "INSERT INTO link (src, dst, kind) SELECT %s, d, 2 FROM unnest(%s::uuid[]) d", (GONE, [n for i, n in enumerate(own) if i % 5][:700]))
for n in own[2::11]: w.run(MUCH if own.index(n) % 5 else OP, "SELECT core_end(%s, 'done')", (n,))
for n in rnd.sample(own, 200):                                                            # the last write is not the order they were made in
    i = own.index(n); w.must(MUCH if i % 5 else OP, "UPDATE node SET body = body || ' ', rev = rev + 1 WHERE id = %s", (n,))
w.run_owner(GONE, "SELECT core_end_rec(%s, 'node.end', '{\"reason\": \"person\", \"because\": null}'::jsonb)", (GONE,))   # as an erase ends a person
w.run(None, "SELECT * FROM core_search_drain(5000, 20000)")
time.sleep(2.2)

ARGS = "('Note', NULL, %s::jsonb, %s, %s, NULL, %s, %s, %s, %s::numeric, %s, %s, %s, %s, %s)"
def page(fn, who, cond, inside, held, ended, f, cur, up, lim, most):
    try: return w.run(who, "SELECT id::text, seq, h, e, v FROM " + fn + ARGS, (cond, inside, held, ended, f) + cur + (up, lim, most))
    except psycopg.Error as e: return e.sqlstate
def pages(fn, *a, lim, most, front=6):
    """the first pages and, from a place further in, a few more"""
    out, cur = [], (None, None, None, None)
    for _ in range(front):
        got = page(fn, *a[:-1], cur, a[-1], lim, most); out.append(got)
        if isinstance(got, str) or len(got) < lim: break
        r = got[-1]; cur = (r[2], r[3], r[4], r[1])
    return out
COND = J({"all": [{"path": "record.n", "op": "eq", "value": 1}]})
NAMES = {MUCH: "much", LITTLE: "little", NONE: "none", PAST: "past", GONE: "gone", OP: "operator"}
def compare(label, fields, most=5000):
    n, rows, bad = 0, 0, []
    for who in NAMES:
        for f in fields:
            for up in (False, True):
                for ended in (False, True):
                    for cond, inside, held in ((None, None, None), (COND, None, None), (None, box, None), (None, None, team)):
                        for lim, front in ((7, 5), (400, 4)):
                            a = pages("core_find_sorted", who, cond, inside, held, ended, f, up, lim=lim, most=most, front=front)
                            b = pages("sorted_whole", who, cond, inside, held, ended, f, up, lim=lim, most=5000, front=front)
                            n += 1; rows += sum(len(x) for x in b)
                            if a != b: bad.append((NAMES[who], f, up, ended, cond is not None, inside is not None, held is not None, lim, [x if isinstance(x, str) else len(x) for x in a], [len(x) for x in b]))
    C.add("%s: %d lists, %d records, page by page" % (label, n, rows), not bad and rows > 5000, (len(bad), bad[:3]))

compare("1 a field no Type lists, and the last write", (None, "due"))
w.run(OP, "SELECT core_node_key('type:Note', %s)", (J({"kind": "Type", "name": "Note", "list_orders": ["due", "n"]}),))
compare("1 the field's index is not filled yet", ("due",))
w.run(None, "SELECT * FROM core_search_drain(5000, 20000)")
C.add("1 the index is filled", w.one("SELECT done FROM sort_kind WHERE kind = 'Note'") is True)
compare("1 the field's index is filled", (None, "due", "n"))
w.su.execute("INSERT INTO search_drain_at (at) SELECT now() WHERE NOT EXISTS (SELECT 1 FROM search_drain_at)"); w.su.execute("UPDATE search_drain_at SET at = now()")
fresh = [new(MUCH, {"kind": "Note", "n": 1, "due": "2026-12-3%dT00:00:00Z" % (i % 2)}) for i in range(9)]
C.add("1 some are still queued for the word index", w.one("SELECT count(*) FROM search_pending") > 0)
def lists(fn): return [pages(fn, who, None, None, None, False, f, up, lim=lim, most=5000) for who in NAMES for f in (None, "due") for up in (False, True) for lim in (7, 400)]
queued = lists("core_find_sorted"); w.run(None, "SELECT * FROM core_search_drain(5000, 20000)")
C.add("1 with records still queued: what the lists say once they are not", w.one("SELECT count(*) FROM search_pending") == 0 and queued == lists("sorted_whole") == lists("core_find_sorted")
      and set(fresh) <= {r[0] for p in queued for x in p for r in x})

low = lambda who, f, cond=None: pages("core_find_sorted", who, cond, None, None, False, f, False, lim=20, most=300)
ref = lambda who, f, cond=None: pages("sorted_whole", who, cond, None, None, False, f, False, lim=20, most=5000)
for f in (None, "due", "n"):
    C.add("2 more than the ceiling to sort, by %s: answered from the front, the same" % (f or "last write"), low(MUCH, f) == ref(MUCH, f) and low(OP, f) == ref(OP, f))
    if f != "n": C.add("2 with a condition, by %s: the same" % (f or "last write"), low(MUCH, f, COND) == ref(MUCH, f, COND))
rare = J({"all": [{"path": "record.other", "op": "eq", "value": 99}]}); none = J({"all": [{"path": "record.n", "op": "eq", "value": 99}]})
C.add("2 what no record fits, by a listed field: its index says so", low(MUCH, "due", none) == [[]])
C.add("2 what no record fits, past the ceiling: refused, not an empty list", low(MUCH, "due", rare) == ["54000"], low(MUCH, "due", rare))
C.add("2 a field no Type lists, past the ceiling: refused", low(MUCH, "title") == ["54000"])
C.add("2 one who reaches little is never refused for what others have", low(LITTLE, "due") == ref(LITTLE, "due") and low(NONE, "due") == [[]] and low(GONE, "due") == [[]])

w.su.execute("ANALYZE sort_key"); w.su.execute("ANALYZE node_head")
def plan(sql): return "\n".join(r[0] for r in w.run_owner(OP, "EXPLAIN " + sql))
place = "((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(left(o.v, 200), ''))"
p = plan("SELECT o.node FROM sort_key o WHERE o.key = '" + OP + "' AND o.kind = 'Note' AND o.field = 'due' AND o.state = 0 AND " + place + " <= (true, true, 1777000000, '2026') ORDER BY (o.v IS NOT NULL) DESC, (o.e IS NOT NULL) DESC,"
         " coalesce(o.e, 0) DESC, coalesce(left(o.v, 200), '') DESC, coalesce(o.v, '') DESC, o.seq DESC LIMIT 20")
C.add("3 a place in a field's order is found by its index", "sort_key_o" in p and "ROW(" in p.split("Index Cond", 1)[-1] and "Seq Scan" not in p, p)
finish("sorted_ways", C, "both ways to a sorted list give the same, for every caller")
