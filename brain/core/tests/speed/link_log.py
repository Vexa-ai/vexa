"""link_log.py · what it costs, in pages, to read the newest ties of a record as its other facts grow, and what the log adds to a tie.

  python3 link_log.py [small] [large]           prints one line of JSON; exit 1 when a cost grows with the record's other facts
  python3 link_log.py weight [ties] [sizes...]  what one more member costs in groups of these sizes (20 and 20,000), with and without the
                                                log's writer; what the log weighs for that many ties, and how long its fill takes for them
Axis: a record's edits (here, its other facts). The record gets 20 ties first, then n other facts. The newest 20 lines of its ties are read
as the halves give them and, where the log is there, from the log. A cost holds when the large one is at most twice the small one plus 50.
"""
import json, os, re, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lc import *

HALVES = ("SELECT f.id, f.body FROM fact f WHERE f.node = %s AND f.source = 'core' AND f.body->>'op' IN ('link.add', 'link.remove', 'link.until')"
          " ORDER BY f.id DESC LIMIT 20")

def plan(w, caller, sql, args=()):
    with As(w.su, caller) as c:
        return "\n".join(r[0] for r in c.execute("EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) " + sql, args))

def pages(text):
    m = re.search(r"Buffers: shared ([^\n]*)", text)
    return sum(int(x) for x in re.findall(r"(?:hit|read)=(\d+)", m.group(1))) if m else 0

def ms(text): return float(re.search(r"Execution Time: ([0-9.]+)", text).group(1))

def act(w, caller, sql):
    """a write measured from inside one function call, so its AFTER triggers are counted with it"""
    w.su.execute("CREATE OR REPLACE FUNCTION pg_temp.act(q text) RETURNS int LANGUAGE plpgsql AS $$ BEGIN EXECUTE q; RETURN 1; END $$")
    t = plan(w, caller, "SELECT pg_temp.act(%s)", (sql,))
    return pages(t), ms(t)

def growth(n):
    w, op = world("speed_link_log_%d" % n)
    there = w.one("SELECT to_regclass('link_log') IS NOT NULL")
    P = person(w, 2, "P")
    x = new(w, P, {"kind": "Note", "text": "x"})
    others = [person(w, 100 + i, "h%d" % i) for i in range(20)]
    with As(w.app, P) as c:
        c.execute("INSERT INTO link (src, dst, kind) SELECT h::uuid, %s, 2 FROM unnest(%s::text[]) h", (x, others))
        c.execute("INSERT INTO fact (node, body, source) SELECT %s, jsonb_build_object('kind', 'Comment', 'i', i), 'chat' FROM generate_series(1, %s) i", (x, n))
    w.su.execute("VACUUM ANALYZE")
    out = {"the newest 20 ties, from the halves": pages(plan(w, P, HALVES, (x,)))}
    if there:
        w.su.execute("SELECT core_link_log_switch(true)")
        q = "SELECT * FROM core_link_history(%s, NULL, 20)"; plan(w, P, q, (x,))      # the first call compiles the function
        out["the newest 20 ties, from the log"] = pages(plan(w, P, q, (x,)))
    return out, there

def weight(ties, sizes):
    w, op = world("speed_link_log_weight")
    there = w.one("SELECT to_regclass('link_log') IS NOT NULL")
    P = person(w, 2, "P")
    out = {}
    say = lambda k, v: (out.__setitem__(k, v), print(json.dumps({k: v}), flush=True))
    t0 = time.time()
    people = max(sizes + (2000,)) + 1
    w.run_owner(P, "INSERT INTO node (id, body) SELECT gen_random_uuid(), '{\"kind\": \"Person\"}' FROM generate_series(1, %s)", (people,))
    ids = [r[0] for r in w.rows("SELECT id::text FROM node WHERE body = '{\"kind\": \"Person\"}'")]
    say("%d people made, s" % people, round(time.time() - t0, 1))
    for size in sizes:
        g = new(w, P, {"kind": "Group", "name": "g%d" % size})
        t0 = time.time()
        w.run_owner(P, "INSERT INTO link (src, dst, kind) SELECT m::uuid, %s, 1 FROM unnest(%s::text[]) m", (g, ids[:size]))
        w.su.execute("VACUUM ANALYZE")
        act(w, P, "INSERT INTO link (src, dst, kind) VALUES ('%s', '%s', 1)" % (ids[size], g))          # warm
        w.run_owner(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (ids[size], g))
        one = "INSERT INTO link (src, dst, kind) VALUES ('%s', '%s', 1)" % (ids[size], g)
        say("one more member in a group of %d: pages, ms" % size, act(w, P, one))
        if there:                                       # the same tie without the log's writer: what the log adds
            w.run_owner(P, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 1", (ids[size], g))
            w.su.execute("ALTER TABLE fact DISABLE TRIGGER fact_link_log")
            say("the same without the log: pages, ms", act(w, P, one))
            w.su.execute("ALTER TABLE fact ENABLE TRIGGER fact_link_log")
    if not ties: return out, there
    # the halves of `ties` adds, written as link_rec writes them, without the links themselves: the log's weight and its fill need only those
    t0 = time.time()
    with As(w.su, P) as c:
        c.execute("SET LOCAL ROLE core_rec")
        c.execute("""INSERT INTO fact (node, body, source)
                     SELECT x.node, jsonb_build_object('op', 'link.add', 'lid', l.lid, 'kind', 2, 'side', x.side), 'core'
                       FROM (SELECT s::uuid AS s, d::uuid AS d, nextval('link_rec_seq') AS lid
                               FROM unnest(%s::text[]) WITH ORDINALITY a(s, i), unnest(%s::text[]) WITH ORDINALITY b(d, j)
                              ORDER BY i, j LIMIT %s) l,
                            LATERAL (VALUES (l.s, 'src'), (l.d, 'dst')) x(node, side)""", (ids[:2000], ids[-60:], ties))
    say("%d ties written as halves, s" % ties, round(time.time() - t0, 2))
    if there:
        say("the log, MB", round(float(w.one("SELECT sum(pg_total_relation_size(relid)) FROM pg_partition_tree('link_log')")) / 1e6, 1))
        say("the facts, MB", round(float(w.one("SELECT pg_total_relation_size('fact')")) / 1e6, 1))
        w.su.execute("DELETE FROM link_log; DELETE FROM link_log_fill")
        w.su.execute("SELECT core_link_log_fill_more(1)")
        t0, calls = time.time(), 0
        while not w.one("SELECT core_link_log_filled()"):
            w.su.execute("SELECT core_link_log_fill_more(5000)"); calls += 1
        say("the fill of them: s, calls of 5,000 facts", [round(time.time() - t0, 2), calls])
        say("check after the fill", w.one("SELECT core_link_log_check()"))
    return out, there

if len(sys.argv) > 1 and sys.argv[1] == "weight":
    out, there = weight(int(sys.argv[2]) if len(sys.argv) > 2 else 100000, tuple(int(a) for a in sys.argv[3:]) or (20, 20000))
    print(json.dumps({"log there": there, **out})); sys.exit(0)
SMALL, LARGE = (int(a) for a in (sys.argv[1:3] if len(sys.argv) > 2 else (200, 2000)))
(small, there), (large, _) = growth(SMALL), growth(LARGE)
grows = [k for k in small if large[k] > 2 * small[k] + 50]
print(json.dumps({"small": SMALL, "large": LARGE, "pages": {k: [small[k], large[k]] for k in small}, "grows": grows, "log there": there}))
sys.exit(1 if [k for k in grows if not there or "log" in k] else 0)
