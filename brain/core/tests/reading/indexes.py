"""The two derived tables that reading/index-collections.sql and reading/index-words.sql add, kept by triggers:
1. After seeded random writes (body edits, grants added and removed, `in` links added and removed, new nodes), search_idx and
   cgrant equal their rebuild (core_*_rebuilt) and an independent computation done in this file from the raw links (it walks `in`
   links itself and never reads closure, search_idx or cgrant). Then the same with 4 writers at once.
2. Planted faults (a row deleted, a row added, in each table) are found by the check, named exactly by the diff, and fixed by the
   repair changing exactly that row; the repair never empties the table; the application role can read neither table nor run upkeep.
3. Write cost with the triggers on and off: node insert, body update, grant add, `in` add, sharing a 1,000-document collection."""
import json, random, re, statistics, threading, time
import psycopg
from lib import *

su, app = fresh_db("core_derived"); fixture("core-company", "core_derived"); w = World("core_derived", su, app); C = Checks(); I = fid
cast = dict(su.execute("SELECT name, id::text FROM fx.cast").fetchall()); ROOT = cast["root"]
numbers = {}
search_check = lambda: w.one("SELECT core_search_check()")
cgrant_check = lambda: w.one("SELECT core_cgrant_check()")

def terms(b): return {t for t in re.split(r"[^0-9a-z_]+", (b or "").lower()) if t and len(t) <= 100}   # the same definition as core_terms (ascii bodies here)
def index_terms(b):
    """terms(b) plus the derived terms (core_find_terms): '#all', and '#kind:<kind>' for a JSON object whose kind is a string of 1..94"""
    ts = terms(b) | {"#all"}
    if (b or "").lstrip().startswith("{"):
        try: j = json.loads(b)
        except ValueError: j = None
        if isinstance(j, dict) and isinstance(j.get("kind"), str) and 1 <= len(j["kind"]) <= 94: ts.add("#kind:" + j["kind"])
    return ts
def truth():
    """search_idx and cgrant from node and link alone: `in` walked here, no closure"""
    links = su.execute("SELECT src::text, dst::text, kind FROM link WHERE kind IN (2, 3, 5)").fetchall()
    body = {n: (b, q) for n, b, q in su.execute("SELECT id::text, body, seq FROM node").fetchall()}
    up = {}
    for s, d, k in links:
        if k == 5: up.setdefault(s, set()).add(d)
    def reach(n):
        seen, st = set(), [n]
        while st:
            for m in up.get(st.pop(), ()):
                if m not in seen: seen.add(m); st.append(m)
        return seen
    keyed = {(s, d) for s, d, k in links if k in (2, 3)} | {(a, n) for n in up for a in reach(n)}
    idx = {(k, t, body[n][1], n) for k, n in keyed for t in index_terms(body[n][0])}   # each entry carries its node's seq
    boxes = {d for s, d, k in links if k == 5}
    cg = {(s, k, d) for s, d, k in links if k in (2, 3) and d in boxes}
    return idx, cg
def stored():
    return ({(k, t, q, n) for k, t, q, n in su.execute("SELECT key::text, term, seq, node::text FROM search_idx").fetchall()},
            {(s, k, d) for s, k, d in su.execute("SELECT src::text, kind, dst::text FROM cgrant").fetchall()})
def equal(tag):
    t, s = truth(), stored(); sc, cc = search_check(), cgrant_check()
    C.add(tag + ": search_idx and cgrant equal their rebuild and the independent computation", t == s and sc == 0 and cc == 0,
          "search_idx %d rows (truth %d, check %d); cgrant %d rows (truth %d, check %d)" % (len(s[0]), len(t[0]), sc, len(s[1]), len(t[1]), cc))

equal("core-company as loaded")
C.add("...and both tables hold rows of every source: grants, collections at two levels, cgrant for the folders and the library",
      w.one("SELECT count(DISTINCT key) FROM search_idx WHERE key IN (SELECT dst FROM link WHERE kind = 5)") >= 4 and w.one("SELECT count(*) FROM cgrant") >= 4)

# ---------- 1. seeded churn by root, on nodes root makes (so every write is allowed) plus the company's groups as grant holders
VOC = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu".split()
r = random.Random(1120)
pool = []
for i in range(40):
    pool.append(w.node(ROOT, 8000 + i, " ".join(r.choice(VOC) for _ in range(4))))
holders = pool[:10] + [cast[x] for x in ("company", "dept_eng", "admins", "member_10", "outsider")]
ops = dict(edit=0, grant=0, ungrant=0, put_in=0, take_out=0, new=0, refused=0)
nxt = [8100]
def step(rr, who=ROOT, c=None):
    x = rr.random()
    try:
        if x < 0.3:
            n = rr.choice(pool); rev = w.one("SELECT rev FROM node WHERE id = %s", (n,))
            w.run(who, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (" ".join(rr.choice(VOC) for _ in range(rr.randint(0, 6))), rev + 1, n), c=c); return "edit"
        if x < 0.5:
            w.run(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (rr.choice(holders), rr.choice(pool), rr.choice((SEE, CHANGE))), c=c); return "grant"
        if x < 0.62:
            g = w.run(who, "SELECT src, kind FROM link WHERE dst = %s AND kind = 2 LIMIT 1", (n := rr.choice(pool),), c=c)
            if g: w.run(who, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = %s", (g[0][0], n, g[0][1]), c=c)
            return "ungrant"
        if x < 0.82:
            w.run(who, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5) ON CONFLICT DO NOTHING", (rr.choice(pool), rr.choice(pool)), c=c); return "put_in"
        if x < 0.96:
            g = w.run(who, "SELECT src, dst FROM link WHERE kind = 5 AND src = ANY(%s::uuid[]) ORDER BY src, dst LIMIT 1 OFFSET %s", (pool, rr.randrange(20)), c=c)
            if g: w.run(who, "DELETE FROM link WHERE src = %s AND dst = %s AND kind = 5", (g[0][0], g[0][1]), c=c)
            return "take_out"
        nxt[0] += 1   # the core mints the id (core_node_new), as core_app on this worker's own connection
        nid = str(w.run(who, "SELECT core_node_new(%s)", (" ".join(rr.choice(VOC) for _ in range(3)),), c=c)[0][0]); pool.append(nid); return "new"
    except psycopg.Error:
        return "refused"                                    # a cycle, a race on the same row: refused writes change nothing
for i in range(1, 1501):
    ops[step(r)] += 1
    if i % 500 == 0: equal("after %d seeded random writes (%s)" % (i, ", ".join("%s %d" % kv for kv in ops.items())))
numbers["churn_ops"] = dict(ops)

# 4 writers at once, 300 writes each, each on its own connection with its own seed
res = {}
def writer(seed):
    c = app_conn(w.db); rr = random.Random(seed); cnt = {}
    for _ in range(300): k = step(rr, c=c); cnt[k] = cnt.get(k, 0) + 1
    c.close(); res[seed] = cnt
ts = [threading.Thread(target=writer, args=(s,)) for s in (11, 12, 13, 14)]; [x.start() for x in ts]; [x.join() for x in ts]
numbers["concurrent_ops"] = res
equal("after 4 writers x 300 random writes at once (%d refused, deadlocks and cycles included)" % sum(v.get("refused", 0) for v in res.values()))

# ---------- 2. planted faults
def fault(table, plant, repair_fn, diff_fn, check_fn):
    su.execute(*plant); d = su.execute("SELECT * FROM %s()" % diff_fn).fetchall(); ck = w.one("SELECT %s()" % check_fn)
    fixed = w.one("SELECT %s()" % repair_fn); return d, ck, fixed
victim = su.execute("SELECT key, term, seq FROM search_idx ORDER BY key, term, seq LIMIT 1 OFFSET 7").fetchone()
for name, plant, what in [
    ("a row deleted", ("DELETE FROM search_idx WHERE key = %s AND term = %s AND seq = %s", victim), "missing"),
    ("a row added", ("INSERT INTO search_idx (key, term, seq, node) SELECT %s, 'zzplanted', n.seq, n.id FROM node n WHERE n.id = %s", (cast["outsider"], cast["page_10_0"])), "extra")]:
    d, ck, fixed = fault("search_idx", plant, "core_search_repair", "core_search_diff", "core_search_check")
    C.add("search_idx, %s: the check says 1, the diff names exactly that row as %s, the repair changes exactly 1 row, then 0" % (name, what),
          ck == 1 and len(d) == 1 and d[0][4] == what and fixed == 1 and search_check() == 0, "diff %s; check %d; repaired %d" % (d, ck, fixed))
cv = su.execute("SELECT src, kind, dst FROM cgrant ORDER BY 1, 2, 3 LIMIT 1").fetchone()
for name, plant, what in [
    ("a row deleted", ("DELETE FROM cgrant WHERE src = %s AND kind = %s AND dst = %s", cv), "missing"),
    ("a row added", ("INSERT INTO cgrant VALUES (%s, 2, %s)", (cast["outsider"], cast["page_10_0"])), "extra")]:
    d, ck, fixed = fault("cgrant", plant, "core_cgrant_repair", "core_cgrant_diff", "core_cgrant_check")
    C.add("cgrant, %s: the check says 1, the diff names exactly that row as %s, the repair changes exactly 1 row, then 0" % (name, what),
          ck == 1 and len(d) == 1 and d[0][3] == what and fixed == 1 and cgrant_check() == 0, "diff %s; check %d; repaired %d" % (d, ck, fixed))
# several at once, then one repair each
su.execute("DELETE FROM search_idx WHERE key = %s", (cast["dept_eng"],)); n_del = w.one("SELECT count(*) FROM core_search_diff()")
su.execute("DELETE FROM cgrant WHERE dst = %s", (cast["library"],)); c_del = cgrant_check()
C.add("several rows lost at once (every row of one key; every cgrant row of the library): found, repaired in one call, then equal to the independent computation",
      n_del > 3 and c_del >= 1 and w.one("SELECT core_search_repair()") == n_del and w.one("SELECT core_cgrant_repair()") == c_del and truth() == stored(), "%d and %d rows" % (n_del, c_del))
for f in ("core_search_repair", "core_cgrant_repair"):
    src = w.one("SELECT prosrc FROM pg_proc WHERE proname = %s", (f,)).lower()
    C.add("%s never empties the table (no TRUNCATE, no DELETE without a condition) and ends with fresh statistics" % f, "truncate" not in src and "where not exists" in src and "analyze" in src)
# a repair while a reader searches: the reader does not wait; a grant write does
hold = connect(w.db); hold.execute("BEGIN"); hold.execute("SELECT core_search_repair()")
t = time.perf_counter(); got = w.run(cast["member_10"], "SELECT count(*) FROM core_search('page', 50)")[0][0]; read_ms = (time.perf_counter() - t) * 1000
done = {}
def grant_now():
    c = w.session(ROOT); c.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (cast["outsider"], pool[0])); c.close(); done["g"] = True
th = threading.Thread(target=grant_now); th.start(); time.sleep(0.4); waited = th.is_alive(); hold.execute("COMMIT"); th.join(); hold.close()
C.add("while a search_idx repair is open: a search does not wait; a grant write waits, then lands, and the index is right",
      read_ms < 300 and got > 0 and waited and done.get("g") and search_check() == 0, "search %.1f ms (%d rows); grant waited: %s" % (read_ms, got, waited))
for q in ("SELECT * FROM search_idx", "SELECT * FROM cgrant", "SELECT core_search_check()", "SELECT core_cgrant_check()", "SELECT core_search_repair()",
          "SELECT core_cgrant_repair()", "SELECT * FROM core_search_rebuilt()", "INSERT INTO search_idx (key, term, seq, node) VALUES (gen_random_uuid(), 'x', 1, gen_random_uuid())"):
    C.refused("the application role cannot run: %s" % q[:60], lambda q=q: w.run(ROOT, q), "permission denied")

# ---------- 3. write cost, triggers on and off (p50 of 300 each, one writer, root, on the fixture plus the churn above)
coll = w.node(ROOT, 9500, "a big collection")
docs = [I(9600 + i) for i in range(1000)]
w.mk(ROOT, "INSERT INTO node (id, body) SELECT x, 'document ' || x || ' about alpha beta gamma delta epsilon zeta eta theta iota kappa' FROM unnest(%s::uuid[]) x", (docs,))
w.must(ROOT, "INSERT INTO link (src, dst, kind) SELECT x, %s, 5 FROM unnest(%s::uuid[]) x", (coll, docs))
TRIG = [("node", "node_search"), ("link", "link_search_i"), ("link", "link_search_d"), ("link", "link_cgrant_i"), ("link", "link_cgrant_d"),
        ("closure", "closure_search_i"), ("closure", "closure_search_d")]
def triggers(on):
    for t, g in TRIG: su.execute("ALTER TABLE %s %s TRIGGER %s" % (t, "ENABLE" if on else "DISABLE", g))
cost = {}; ctr = [20000]
s = w.session(ROOT)
BODY = "word%d alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega one two three four five"
def timed(fn, n=300):
    lat = []
    for i in range(n):
        t = time.perf_counter(); fn(i); lat.append(time.perf_counter() - t)
    return round(pct(lat, .5), 3)
def run_costs(tag):
    out = {}
    base = ctr[0]; ctr[0] += 1000
    made = {}   # the core mints the ids; later cells name them by the same index
    out["node insert (30-word body)"] = timed(lambda i: made.__setitem__(i, s.execute("SELECT core_node_new(%s)", (BODY % i,)).fetchone()[0]))
    out["body update (all 30 words change)"] = timed(lambda i: s.execute("UPDATE node SET body = %s, rev = rev + 1 WHERE id = %s", (("x%d " % i) + BODY.replace("a", "o") % i, made[i])))
    out["grant add (see, on a 30-word node)"] = timed(lambda i: s.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (cast["dept_eng"], made[i])))
    out["grant remove"] = timed(lambda i: s.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (cast["dept_eng"], made[i])))
    out["in add (a 30-word node into the 1,000-document collection)"] = timed(lambda i: s.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (made[i], coll)))
    out["share the 1,000-document collection with a group, then end it"] = timed(lambda i: (s.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (cast["dept_sales"], coll)),
                                                                                      s.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (cast["dept_sales"], coll))), 50)
    cost[tag] = out
r0 = w.one("SELECT count(*) FROM search_idx")
s.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 2)", (cast["outsider"], coll)); share_rows = w.one("SELECT count(*) FROM search_idx") - r0
s.execute("DELETE FROM link WHERE src = %s AND dst = %s AND kind = 2", (cast["outsider"], coll))
run_costs("triggers on")
triggers(False); run_costs("triggers off"); triggers(True)
C.add("after the timed writes with the triggers off, the check finds the difference; one repair each brings both back to their rebuild",
      search_check() > 0 and w.one("SELECT core_search_repair()") > 0 and w.one("SELECT core_cgrant_repair()") >= 0 and search_check() == 0 and cgrant_check() == 0 and truth() == stored())
numbers["write_cost_p50_ms"] = {op: dict(on=cost["triggers on"][op], off=cost["triggers off"][op], extra=round(cost["triggers on"][op] - cost["triggers off"][op], 3)) for op in cost["triggers on"]}
numbers["share_1000_document_collection_search_rows_written"] = share_rows
C.add("sharing a 1,000-document collection writes only the collection's own terms into search_idx (keyed by where the grant sits)", share_rows == len(index_terms("a big collection")), "%d rows" % share_rows)
numbers["search_idx_rows"] = w.one("SELECT count(*) FROM search_idx"); numbers["cgrant_rows"] = w.one("SELECT count(*) FROM cgrant")
s.close()
for op, v in numbers["write_cost_p50_ms"].items(): print("cost", op, v, flush=True)
C.add("end: no node without a lasting change link; closure has 0 differences", unruly(su) == 0 and w.one("SELECT core_closure_check()") == 0)
wc = numbers["write_cost_p50_ms"]
finish("indexes", C, "derived tables: search_idx and cgrant equal their rebuild after 1,500 seeded + 1,200 concurrent random writes; 4 planted faults found and repaired; "
       "triggers add %.2f ms to a node insert, %.2f to a body update, %.2f to a grant add" % (wc["node insert (30-word body)"]["extra"], wc["body update (all 30 words change)"]["extra"], wc["grant add (see, on a 30-word node)"]["extra"]),
       numbers, "the core-company fixture plus 40+ nodes, a 1,000-document collection and the random writes; seeds 1120 and 11 to 14; faults planted by the stand's superuser; "
       "write costs: p50 of 300 writes (50 for the share) by one writer, role core_app, each statement its own transaction, synchronous_commit off; "
       "triggers off = the seven triggers of reading/index-collections.sql and reading/index-words.sql disabled (closure, rules, record and walls stay on)")
