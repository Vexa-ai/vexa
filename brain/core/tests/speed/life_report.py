"""The health report's count of records by kind reads the same pages with 2,000 records of a kind as with 20,000: measured by
EXPLAIN (ANALYZE, BUFFERS); the records are written as people write them, each in a transaction of its own, by 100 clients at once;
the second must stay within 1.25 x the first + 50 pages. A database without the kept counts is asked the way
the size rows ask it today: every head, joined with the ends."""
import json, threading
from lib import *

w = World("core_life_report"); C = Checks()
A = w.person(9871, "writer")
KEPT = w.one("SELECT to_regprocedure('core_report.life_report()') IS NOT NULL")
ASK = ("SELECT * FROM core_report.life_report()" if KEPT else
       """SELECT h.kind, CASE WHEN e.node IS NULL THEN 'live' ELSE 'ended' END AS state, count(*)
            FROM node_head h LEFT JOIN node_end e ON e.node = h.node GROUP BY 1, 2""")

def make(k, clients=100):
    def one(n):
        c = app_conn("core_life_report")
        for i in range(n): w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'i', %s)::text)", (i,), c=c)
        c.close()
    ts = [threading.Thread(target=one, args=(k // clients,)) for _ in range(clients)]
    for t in ts: t.start()
    for t in ts: t.join()

def pages():
    w.su.execute("SET jit = off"); w.su.execute(ASK).fetchall()
    p = w.su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + ASK).fetchone()[0][0]["Plan"]
    rows = w.su.execute(ASK).fetchall()
    h = w.su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT * FROM core_report.size_rows()").fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0), rows, h.get("Shared Hit Blocks", 0) + h.get("Shared Read Blocks", 0)

runs = {}
for size, add in ((2000, 2000), (20000, 18000)):
    make(add)
    if KEPT: w.su.execute("SELECT core_life_fill_more(100)")    # a turn of the drain, which runs all the time
    w.su.execute("ANALYZE"); runs[size] = pages()
    if KEPT: print("%d records: life_count's file %d pages" % (size, w.one("SELECT pg_relation_size('life_count') / 8192")), flush=True)
(p1, r1, h1), (p2, r2, h2) = runs[2000], runs[20000]
cards = lambda rows: sum(r[1] if KEPT else r[2] for r in rows if r[0] == ("other" if KEPT else "Card") and (KEPT or r[1] == "live"))
C.add("the count: 2,000 then 20,000 live Cards", (cards(r1), cards(r2)) == (2000, 20000), (cards(r1), cards(r2)))
C.add("2,000 -> 20,000 records of a kind reads the same pages", p2 <= 1.25 * p1 + 50, "%d -> %d pages" % (p1, p2))
print("the whole health report (size_rows, with its bounded samples of facts and search): %d -> %d pages" % (h1, h2), flush=True)
finish("life_report", C, "records by kind, %s" % ("from the kept counts" if KEPT else "from every head"), {"pages": [p1, p2], "health_report_pages": [h1, h2], "kept": KEPT})
