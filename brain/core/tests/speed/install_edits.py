"""The look at a release of one package reads the same pages whether its records were edited 200 times or 2,000, and whether the brain
holds five other packages or fifty. The release ends half of the package's records, so every question an install asks of a record's
hands is asked: whether the operator alone wrote it, whether another hand edited it, how many statements others made on it. One record
has an edit by a person and a statement. Measured by EXPLAIN (ANALYZE, BUFFERS) of the look (core_apply, only_try); the larger brain may
read no more than 1.25 x the smaller + 50 pages. Seconds are printed beside the pages; they are the brain's part of an install only."""
import json, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from lib import *

C = Checks(); J = json.dumps
w = World("speed_install_edits"); w.mk(ALL, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
OP = w.person(9961, J({"kind": "Person", "name": "operator"})); w.su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
X = w.person(9962, J({"kind": "Person", "name": "a person"}))
R = 20                                                    # records of the package
HAS_ROWS = w.one("SELECT to_regproc('core_pkg_rows') IS NOT NULL")

def release(pkg, v, keep=lambda i: True):
    s = "setup:%s/%d" % (pkg.lower(), v)
    return [{"package": pkg, "scope": "all", "version": "%d.0.0" % v, "records":
             [{"key": s, "body": {"kind": "Setup", "name": pkg, "version": v, "shape": "Setup/1"}, "grants": [{"kind": "see", "holder": ALL}]}] +
             [{"key": "page:%s/r%d" % (pkg.lower(), i), "body": {"kind": "Page", "name": "r%d" % i, "text": "word " * 150},
               "links": [{"kind": "in", "dst_key": s}]} for i in range(R) if keep(i)]}]

def put(rel):
    d = w.run(OP, "SELECT core_apply(%s::json, only_try => true)", (J(rel),))[0][0]
    if d.get("changes"): w.run(OP, "SELECT core_apply(%s::json, looked_at => %s)", (J(rel), d["digest"]))

def others(a, b):
    for p in range(a, b): put(release("O%d" % p, 1))

def edits(k):
    s = w.session(OP)
    for j in range(k):
        s.execute("UPDATE node SET body = jsonb_set(body::jsonb, '{n}', to_jsonb(rev))::text, rev = rev + 1 WHERE id = %s", (P[j % R],))
    s.close()

NEXT = J(release("P", 2, keep=lambda i: i % 2 == 0))
LOOK = "SELECT core_apply(%s::json, only_try => true)"

def look(rows=None):
    with As(w.app, OP) as c:
        c.execute("SET LOCAL jit = off")
        if rows: c.execute("SELECT set_config('core.pkg_rows', %s, true)", (rows,))
        c.execute(LOOK, (NEXT,))                                      # the catalog and the plans: not the release's cost
        t0 = time.perf_counter(); c.execute(LOOK, (NEXT,)); s = time.perf_counter() - t0
        p = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + LOOK, (NEXT,)).fetchone()[0][0]["Plan"]
    return p.get("Shared Hit Blocks", 0) + p.get("Shared Read Blocks", 0), round(s, 3)

put(release("P", 1)); others(0, 5)
P = [w.one("SELECT core_apply_id(%s, NULL, %s)", (OP, "page:p/r%d" % i)) for i in range(R)]
w.link(OP, X, P[1], CHANGE); w.link(OP, X, P[3], CHANGE)
w.run(X, "UPDATE node SET body = body, rev = rev + 1 WHERE id = %s", (P[1],))
w.run(X, "INSERT INTO fact (node, body, source) VALUES (%s, '{\"note\": 1}', 'plain')", (P[3],))

runs = {}
def measure(name):
    w.su.execute("VACUUM ANALYZE")
    runs[name] = {"rows": look("on") if HAS_ROWS else None, "history": look("off") if HAS_ROWS else look()}
edits(200 - 1); measure("200 edits, 5 others")
edits(1800); measure("2,000 edits, 5 others")
others(5, 50); measure("2,000 edits, 50 others")

way = "rows" if HAS_ROWS else "history"
(a, _), (b, _), (c, _) = runs["200 edits, 5 others"][way], runs["2,000 edits, 5 others"][way], runs["2,000 edits, 50 others"][way]
C.add("200 -> 2,000 edits of the package's records: the look reads the same pages", b <= 1.25 * a + 50, "%d -> %d pages" % (a, b))
C.add("5 -> 50 other packages: the look reads the same pages", c <= 1.25 * b + 50, "%d -> %d pages" % (b, c))
if HAS_ROWS:
    h = [runs[k]["history"][0] for k in runs]
    C.add("the same brain read from the history still grows: the test can see it", h[1] > 1.25 * h[0] + 50, h)
print(J(runs))
finish("install_edits", C, "an install's look, %s" % way, runs)
