"""Plan budgets per route (corefast.1, 27 Nov 2026): the class "a scan filtered row by row through the access check" (the tool list's
DECLARED judged every `in` link by the row policies: 3.3 s for a 35k-grant owner on the stand; whoami's own space 847 ms; /v1/count
5.1 s on a live deployment for 9.6k grants). Each route's statement, read from the served code, runs as a 10k-grant owner with EXPLAIN (ANALYZE,
BUFFERS) twice: over a database of N filler nodes and `in` links, then of 10 x N. A route passes when its buffers stay within its budget
AND do not grow with the database (the second run within 1.25 x the first + 50): its cost is its answer's, not the database's.
PLAN_BUDGET_N sets N (default 20,000; 100,000 gives the ~1M-node run)."""
import ast, json, os, re, time
from lib import *

API = os.path.join(REPO, "core", "api")
def consts(f):
    return {n.targets[0].id: n.value.value for n in ast.parse(open(os.path.join(API, f)).read()).body if isinstance(n, ast.Assign)
            and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
SRV, MCP = consts("server.py"), consts("mcp.py")
def count_sql(d):   # server.count_sql, from the served constants
    if d == "in": return SRV["COUNT_SQL"].format(a="src", b="dst", fast="false", fastx="false")
    return SRV["COUNT_SQL"].format(a="dst", b="src", fast=SRV["COUNT_FAST"].format(t="l"), fastx=SRV["COUNT_FAST"].format(t="x"))
COUNT, COUNT_OUT = count_sql("in"), count_sql("out")
DECLARED = MCP["DECLARED_CALL"]   # served since step 31 (core_declared); MCP["DECLARED"] is the fallback for a database before it
N = int(os.environ.get("PLAN_BUDGET_N", "20000"))

su, app = fresh_db("core_plan_budget"); w = World("core_plan_budget", su, app); C = Checks()
A = w.person(9801, "owner"); B = w.person(9802, "member")
mk = lambda who, body: w.run(who, "SELECT core_node_new(%s)::text", (json.dumps(body),))[0][0]
G = mk(A, {"kind": "Group"}); w.join(A, B, G)
COL = mk(A, {"kind": "Collection", "name": "box"})
own = [r[0] for r in w.run(A, "SELECT core_node_new(json_build_object('kind', 'Card', 'i', g)::text)::text FROM generate_series(1, 10000) g")]
w.run(A, "INSERT INTO link (src, dst, kind) SELECT x::uuid, %s, 5 FROM unnest(%s::text[]) x", (COL, own))     # 10k filed in the box
for s in range(2):
    S = mk(A, {"kind": "Setup", "name": "s%d" % s, "version": 1}); w.link(A, G, S, 110); w.link(A, G, S, SEE)
    for t in range(10):
        T = mk(A, {"kind": "Tool", "name": "t%d_%d" % (s, t), "calls": []}); w.link(A, T, S, IN)

# the page path (step 31): a node with 2,000 facts of every source (the fact page judged each one before), a page of 200 ends with
# 5 facts each, and one stream window of 1,000 facts on 200 nodes, half of them hidden from the owner
reserved = w.one("SELECT r.source FROM core_reserved_source r ORDER BY 1 LIMIT 1")
BIG = mk(A, {"kind": "Card", "name": "big"})
su.execute("SET session_replication_role = replica")
su.execute("""INSERT INTO fact (node, body, source, by) SELECT %s, jsonb_build_object('kind', (ARRAY['note','stage','run'])[1 + g %% 3], 'g', g),
                (ARRAY['plain','core','core:rule','consent','confirm',%s,'worker'])[1 + g %% 7], %s FROM generate_series(1, 2000) g""", (BIG, reserved, A))
su.execute("""INSERT INTO fact (node, body, source, by) SELECT n::uuid, jsonb_build_object('kind', (ARRAY['note','stage','next'])[1 + g %% 3], 'g', g),
                'plain', %s FROM unnest(%s::text[]) n, generate_series(1, 5) g""", (A, own[:200]))
su.execute("SET session_replication_role = origin")
WLO = w.one("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric")
HID = [mk(B, {"kind": "Card", "hidden": i}) for i in range(100)]
su.execute("SET session_replication_role = replica")
su.execute("""INSERT INTO fact (node, body, source, by) SELECT n::uuid, jsonb_build_object('kind', 'note', 'g', g), 'plain', %s
                FROM unnest(%s::text[]) n, generate_series(1, 5) g""", (A, own[200:300] + HID))
su.execute("SET session_replication_role = origin")
WHI = w.one("SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric")

def filler(n):
    """n nodes nobody may see and n `in` links among them, written past the triggers (session_replication_role): database size only"""
    su.execute("SET session_replication_role = replica")
    su.execute("""INSERT INTO node (id, body, rev, by) SELECT core_new_id(), json_build_object('kind', CASE WHEN g %% 7 = 0 THEN 'Collection' ELSE 'Card' END,
                    'g', g, 'pad', repeat('x', 120))::text, 1, %s FROM generate_series(1, %s) g""", (A, n))
    su.execute("""INSERT INTO link (src, dst, kind, by) SELECT a.id, b.id, 5, %s FROM
                    (SELECT id, row_number() OVER () r FROM node WHERE body LIKE '%%"pad"%%' ORDER BY id DESC LIMIT %s) a
                    JOIN (SELECT id, row_number() OVER () r FROM node WHERE body LIKE '%%"pad"%%' ORDER BY id LIMIT %s) b ON b.r = a.r AND a.id <> b.id
                    ON CONFLICT DO NOTHING""", (A, n, n))
    su.execute("SET session_replication_role = origin"); su.execute("ANALYZE")

PLANS = {}
def buffers(sql, a, caller=A, name=None):
    """the statement as served: a is None means it is executed with no parameters (its % signs go to the server as written)"""
    with As(app, caller) as c:
        c.execute("SET LOCAL jit = off")
        cur = c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql) if a is None else c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql, a)
        p = cur.fetchone()[0][0]
    if name: PLANS[name] = json.dumps(p)
    return p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0), p["Execution Time"]

SH = "00000000-0000-0000-0000-0000000000ff"
ROUTES = [   # route, statement, args, budget (buffers) for a 10k-grant owner
    ("whoami own space (SPACE)", SRV["SPACE"], {"me": A, "h": [A, G], "gone": False}, 2500),
    ("/v1/count, 10k links in", COUNT, {"n": COL, "k": 5, "gone": False}, 160000),   # 16 per counted link: each other end is checked once, exactly
    ("/v1/count, the owner's 10k change grants out", COUNT_OUT, {"n": A, "k": 3, "gone": False}, 40000),   # live grants of the caller's side: no per-link check
    ("MCP tool list (core_declared)", DECLARED, {"sh": SH}, 3000),
    ("node page, 2,000 facts, kinds asked (core_node_page)", SRV["NODE_PAGE"], {"n": BIG, "before": None, "kinds": ["stage", "spend"], "flim": 50}, 1500),
    ("node page, default 50 facts (core_node_page)", SRV["NODE_PAGE"], {"n": BIG, "before": None, "kinds": None, "flim": 50}, 600),
    ("node page, newest fact of a 2,000-fact node (core_node_page)", SRV["NODE_PAGE"], {"n": BIG, "before": None, "kinds": None, "flim": 1}, 60),
    ("node ends, 200 ends with last facts (core_node_ends)", SRV["NODE_ENDS_FN"], {"ids": own[:200], "cap": 8 << 20, "lfk": ["stage", "next"], "lfscan": 200}, 8000),
    ("stream window, 1,000 facts on 200 nodes (core_stream)", "SELECT * FROM core_stream(%(lo)s, %(hi)s, now(), 0, NULL, 1000)", {"lo": WLO, "hi": WHI}, 6000),
    ("MCP landed tools", "SELECT * FROM core_landed_tools()", {}, 1500),
    ("MCP initialize (SETUPS)", MCP["SETUPS"], None, 1500),     # executed with no parameters, as mcp.instructions does
]
runs = {}
for size in (N, 10 * N):
    filler(size - (N if size != N else 0))
    for name, sql, a, budget in ROUTES:
        runs.setdefault(name, []).append(buffers(sql, a, name=name))
total = w.one("SELECT count(*) FROM node")
def without_index():
    """the tool list as it ran before step 30's node_tool index (dropped in a transaction that is rolled back): the before number"""
    su.execute("BEGIN"); su.execute("DROP INDEX node_tool"); su.execute("SET LOCAL ROLE core_app")
    su.execute("SELECT set_config('core.caller', %s, true)", (A,)); su.execute("SET LOCAL jit = off")
    p = su.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + MCP["DECLARED"], {"sh": SH}).fetchone()[0][0]; su.execute("ROLLBACK")
    return p["Plan"].get("Shared Hit Blocks", 0) + p["Plan"].get("Shared Read Blocks", 0), p["Execution Time"]
before = without_index()
print("DECLARED at %d nodes, 10k-grant owner: as before step 30 (no node_tool) %d buffers %.1f ms; core_declared %d buffers %.1f ms"
      % (total, before[0], before[1], runs["MCP tool list (core_declared)"][1][0], runs["MCP tool list (core_declared)"][1][1]), flush=True)
for name, sql, a, budget in ROUTES:
    (b1, t1), (b2, t2) = runs[name]
    C.add("%s: within %d buffers over %d nodes" % (name, budget, total), b2 <= budget, "%d buffers, %.1f ms" % (b2, t2))
    C.add("%s: does not grow with the database (%d -> %d nodes)" % (name, N, total), b2 <= 1.25 * b1 + 50,
          "%d -> %d buffers, %.1f -> %.1f ms" % (b1, b2, t1, t2))
# the plan names the intended index (small test data must not hide a scan of a big table): read from the 10 x N run
# core_declared reads node_tool inside the function: its budget and growth hold it. SETUPS (12 Dec 2026): since step 66 its landing EXISTS
# is a plain semi-join, so the planner may start from the caller's landing links (link_other_pkey) instead of node_setup; either
# is a bounded index path, and the budget, growth and no-seq-scan checks above still hold it
INTENDED = {"MCP initialize (SETUPS)": ("node_setup", "link_other_pkey")}
for name, *_ in ROUTES:
    pl = json.loads(PLANS[name])
    scans = []
    def walk_(n):
        if n.get("Node Type") == "Seq Scan" and n.get("Relation Name") in ("node", "link", "link_member", "link_grant", "link_other", "fact", "closure"):
            read = (n.get("Actual Rows", 0) + n.get("Rows Removed by Filter", 0)) * n.get("Actual Loops", 0)
            if read > 20000: scans.append("%s (%d rows read)" % (n["Relation Name"], read))   # executed, over a big table: the class this guards
        for k in n.get("Plans", []): walk_(k)
    walk_(pl["Plan"])
    C.add("%s: no executed sequential scan over 20,000 rows of node, link, fact or closure" % name, not scans, scans)
    if name in INTENDED:
        C.add("%s: the plan reads %s" % (name, " or ".join(INTENDED[name])), any(x in PLANS[name] for x in INTENDED[name]), PLANS[name][:300])
# what brain-api offers (mcp.declared): the kept rows of the tool list (landed on the caller's side as it sees it, or the operator's
# parent) and core_landed_tools (a setup landed on a group the caller is in); the owner made G but is not in it
def offered(who):
    with As(app, who) as c:
        kept = {json.loads(r[1])["name"] for r in c.execute(DECLARED, {"sh": SH}).fetchall() if r[6] is not None or r[7]}
        return kept | {json.loads(r[0])["name"] for r in c.execute("SELECT body FROM core_landed_tools()").fetchall()}
nb, na = offered(B), offered(A)
C.add("the member is offered the 20 tools landed on its group", len(nb) == 20, sorted(nb)[:5])
C.add("...and the owner, who made the group but is not in it, none", len(na) == 0, sorted(na)[:5])
su.close(); app.close()
nums_before = {"declared_without_index": {"buffers": before[0], "ms": round(before[1], 1)}}
nums = {name: {"buffers": [runs[name][0][0], runs[name][1][0]], "ms": [round(runs[name][0][1], 1), round(runs[name][1][1], 1)]} for name, *_ in ROUTES}
finish("20_plan_budget", C, "plan budgets at %d nodes, 10k-grant owner: " % total + "; ".join("%s %d buf %.1f ms" % (k, v["buffers"][1], v["ms"][1]) for k, v in nums.items()),
       dict(nums, **nums_before), "core/sql at step 31; filler nodes and links written past the triggers (invisible to the owner); EXPLAIN as core_app, jit off")
