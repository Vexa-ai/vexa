"""core/tests/88_find_eq.py: find reads a set of values of a listed field from the order index (core/sql/70-order-index.sql, schema step 66).
0. The step is nodata: shared/deploy/migrations/66.sql, run again on this populated database, writes no row, and the bodies it makes are
   core/sql's (the same prosrc as a fresh install).
1. core_find and core_find_sorted answer the same records with the index done as without it, and with it absent or part-filled (then
   it is not read). Without it is the same where two levels down ({"all": [{"all": [where]}]}: the same condition, no item of which
   asks for a set or bounds a field). Several callers (records shared with some, in a group, in a collection), both directions, lim and
   scan small and large, every page through the cursor, inside and held_by, ended, and wheres of eq and in over strings (case, a
   trailing space, accents) and numbers (2 and 2.0, a string "2", true), the Shell's lookup (an any of eq on one field, nine names),
   a set beside a range, a set on a field the Type does not list, an any over two fields, an in with null, values of the wrong type
   (never read from the index), absent fields, records whose field is null, a number, an array.
2. A set reads only its rows: the candidates are the rows of those values (core_order_cands), not the kind's; the read is an index
   read (no sequential read of order_idx, the plan names order_idx_s / order_idx_x), and the time of the nine-name lookup."""
import datetime, json, random, time
from lib import *

su, app = fresh_db("core_find_eq"); w = World("core_find_eq", su, app); C = Checks()
J = json.dumps
OP = w.one("SELECT core_operator()::text")
if OP is None:                                                   # as 60_keys: name an operator when the fresh database has none
    OP = w.person(9801, J({"kind": "Person", "name": "operator"}))
    with su.transaction(): su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ANA, BEN = w.person(9802, J({"kind": "Person", "name": "ana"})), w.person(9803, J({"kind": "Person", "name": "ben"}))
GRP = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "g"}),))[0][0]
SHELF = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Shelf"}),))[0][0]
w.link(OP, BEN, GRP, CHANGE)
rnd = random.Random(88)


def new(caller, body): return w.run(caller, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0]
def type_at(name, body):
    return w.run(OP, "SELECT id::text FROM core_node_key(%s, %s)", ("type:" + name, J(body)))[0][0]
def fill(kind, lim=1000):
    k = 0
    while True:
        k += 1
        r = w.run_owner(OP, "SELECT core_order_fill(%s, %s)", (kind, lim))[0][0]
        if r is None or k > 10000: return k
def state(kind): return w.run_owner(OP, "SELECT upto IS NOT NULL, done FROM order_fill WHERE kind = %s", (kind,))


# ── the records: a kind whose Type lists name, size and tag ───────────────────────────────────────────────────────────────
type_at("Firm", {"kind": "Type", "name": "Firm", "list_orders": ["name", "size", "tag"]})
ODD = ["Acme", "acme", "Acme ", "Beta", "é", "é", "Ä"]
recs = []
for i in range(2500):
    who = rnd.choice([OP, OP, ANA, BEN])
    b = {"kind": "Firm", "n": i}
    r = rnd.random()
    if r < 0.75: b["name"] = "Firm %d" % rnd.randrange(400)
    elif r < 0.88: b["name"] = rnd.choice(ODD)
    elif r < 0.9: b["name"] = None
    elif r < 0.92: b["name"] = rnd.choice([5, 5.0, 7])
    elif r < 0.93: b["name"] = ["Acme"]
    elif r < 0.94: b["name"] = {"v": "Acme"}
    if rnd.random() < 0.8: b["size"] = rnd.choice([0, 1, 1.0, 2, 2.0, 2.5, -3, 1e3, "2", True, None] + list(range(10, 90)))
    if rnd.random() < 0.5: b["tag"] = rnd.choice(["a", "b", "c"])
    if rnd.random() < 0.2: b["free"] = rnd.choice(["Acme", "x"])
    n = new(who, b); recs.append(n)
    if who == OP and rnd.random() < 0.3: w.link(OP, ANA, n, rnd.choice([SEE, CHANGE]))
    if who == OP and rnd.random() < 0.1: w.link(OP, GRP, n, SEE)
    if who == OP and rnd.random() < 0.2: w.link(OP, n, SHELF, IN)
for n in rnd.sample(recs, 120):
    by = w.one("SELECT by::text FROM node WHERE id = %s", (n,))
    try: w.run(by, "SELECT core_end(%s, 'test')", (n,))
    except Exception: pass
fill("Firm")
C.add("the kind is filled", state("Firm") == [(True, True)])
with su.transaction(): su.execute("ANALYZE order_idx")


def page_all(caller, cond, inside, held, hk, ended, up, lim, scan):
    out, below, guard = [], None, 0
    while guard < 2000:
        guard += 1
        rows = w.run(caller, "SELECT id::text, seq FROM core_find('Firm', NULL, %s::jsonb, %s, %s, %s, %s, %s, %s, %s, %s)",
                     (J(cond), inside, held, hk, ended, below, up, lim, scan))
        out += [r[0] for r in rows if r[0]]
        if not rows: break
        nxt = rows[-1][1]
        if rows[-1][0] is not None and len([r for r in rows if r[0]]) < lim: break
        if nxt == below: break
        below = nxt
    return out


def sorted_all(caller, cond, up, f):
    return [r[0] for r in w.run(caller, "SELECT id::text FROM core_find_sorted('Firm', NULL, %s::jsonb, NULL, NULL, NULL, false, %s, NULL, NULL, NULL, NULL, %s, 5000, 5000)",
                                (J(cond), f, up))]


EQ = lambda f, v: {"path": "record." + f, "op": "eq", "value": v}
NINE = ["Firm %d" % k for k in (3, 17, 42, 99, 123, 256, 300, 399)] + ["Acme"]
READ = [   # (where, the field the index is read by, or None)
    ({"any": [EQ("name", v) for v in NINE]}, "name"),                                        # the Shell's lookup of records by name
    ({"all": [EQ("name", "Acme")]}, "name"),
    ({"all": [EQ("name", "acme")]}, "name"),
    ({"all": [EQ("name", "Acme ")]}, "name"),
    ({"all": [EQ("name", "é")]}, "name"),                                                     # not e + combining accent
    ({"all": [EQ("size", 2)]}, "size"),                                                       # 2 and 2.0, not "2"
    ({"all": [EQ("size", 1.0)]}, "size"),
    ({"all": [EQ("size", 1000)]}, "size"),                                                    # 1e3 as written in the record
    ({"all": [EQ("size", -3)]}, "size"),
    ({"all": [EQ("name", 5)]}, "name"),                                                       # a number on a field mostly strings
    ({"all": [{"path": "record.name", "op": "in", "value": ["Acme", "Beta", "Firm 7"]}]}, "name"),
    ({"all": [{"path": "record.size", "op": "in", "value": [2, "2"]}]}, "size"),                # strings by s, numbers by x
    ({"any": [EQ("size", 2), {"path": "record.size", "op": "in", "value": [0, "2"]}]}, "size"),
    ({"all": [{"path": "record.size", "op": "ge", "value": 1}, {"any": [EQ("name", "Acme"), EQ("name", "Beta")]}]}, "name"),   # a set before a range
    ({"all": [EQ("name", "Acme"), {"path": "record.name", "op": "lt", "value": "B"}]}, "name"),
    ({"all": [EQ("name", "Acme"), EQ("name", "Beta")]}, "name"),                              # two sets: none
    ({"all": [EQ("name", "Acme"), EQ("tag", "a")]}, "name"),
    ({"all": [EQ("name", "Nobody")]}, "name"),
    ({"all": [{"path": "record.size", "op": "gt", "value": 0}], "any": [EQ("name", "Acme")]}, "size"),   # all first: the any is not read
    ({"all": [EQ("free", "Acme")]}, None),                                                    # not listed
    ({"any": [EQ("name", "Acme"), EQ("size", 2)]}, None),                                     # an any over two fields
    ({"any": [EQ("name", "Acme"), {"path": "record.name", "op": "exists"}]}, None),
    ({"all": [EQ("name", True)]}, None),
    ({"all": [EQ("name", None)]}, None),
    ({"all": [EQ("name", ["Acme"])]}, None),
    ({"all": [{"path": "record.name", "op": "in", "value": ["Acme", None]}]}, None),
    ({"all": [{"path": "record.name", "op": "in", "value": []}]}, None),
    ({"all": [{"path": "record.name", "op": "ne", "value": "Acme"}]}, None),
    ({"all": [{"all": [EQ("name", "Acme")]}]}, None),
    ({"any": []}, None),
]
diffs, compared, wrong = [], 0, []
for cond, want in READ:
    got = w.one("SELECT core_order_field('Firm', %s::jsonb)", (J(cond),))
    if got != want: wrong.append((cond, got, want))
    ref = {"all": [{"all": [cond]}]}
    if w.one("SELECT core_order_field('Firm', %s::jsonb)", (J(ref),)) is not None: wrong.append(("ref read", cond))
    for caller in (OP, ANA, BEN):
        for up in (False, True):
            for lim, scan in (((1, 3), (7, 20), (100, 1000), (1000, 1000)) if cond is READ[0][0] else ((7, 20), (1000, 1000))):
                for inside, held, hk, ended in ((None, None, None, False), (None, None, None, True), (None, GRP, 2, False), (SHELF, None, None, False)):
                    if held and caller == ANA: continue
                    a = page_all(caller, cond, inside, held, hk, ended, up, lim, scan)
                    b = page_all(caller, ref, inside, held, hk, ended, up, lim, scan)
                    compared += 1
                    if a != b: diffs.append((cond, caller, up, lim, scan, held, ended, len(a), len(b)))
        for f in ("name", "size", None):
            for up in (False, True):
                a, b = sorted_all(caller, cond, up, f), sorted_all(caller, ref, up, f)
                compared += 1
                if a != b: diffs.append(("sorted", cond, caller, up, f, len(a), len(b)))
C.add("each where reads the index by the field it asks a set of (or bounds), and only those", not wrong, wrong[:4])
C.add("core_find and core_find_sorted: the same records, pages and order with the index as without it (%d reads)" % compared, not diffs, diffs[:3])
hits = len(page_all(OP, READ[0][0], None, None, None, False, False, 100, 1000))
C.add("the nine-name lookup finds records (the check is not empty)", hits > 9, hits)


def same_unread(label):
    d, k, u = [], 0, 0
    for cond, _ in READ:
        u += 1 if w.one("SELECT core_order_field('Firm', %s::jsonb)", (J(cond),)) else 0
        ref = {"all": [{"all": [cond]}]}
        for caller in (OP, ANA):
            for up in (False, True):
                a, b = page_all(caller, cond, None, None, None, False, up, 7, 20), page_all(caller, ref, None, None, None, False, up, 7, 20)
                k += 1
                if a != b: d.append((cond, caller, up, len(a), len(b)))
            a, b = sorted_all(caller, cond, True, "name"), sorted_all(caller, ref, True, "name")
            k += 1
            if a != b: d.append(("sorted", cond, caller, len(a), len(b)))
    C.add("index %s: not read, the same records (%d reads)" % (label, k), u == 0 and not d, (u, d[:3]))


# ── 2. only the set's rows are read, by index ────────────────────────────────────────────────────────────────────────────
cond = READ[0][0]
n_set = w.run_owner(OP, "SELECT count(*) FROM core_order_cands('Firm', 'name', %s::jsonb, NULL, false, 100000)", (J(cond),))[0][0]
n_rows = w.run_owner(OP, "SELECT count(*) FROM order_idx WHERE kind = 'Firm' AND field = 'name' AND s = ANY (%s)", (NINE,))[0][0]
n_kind = w.run_owner(OP, "SELECT count(*) FROM order_idx WHERE kind = 'Firm' AND field = 'name'")[0][0]
C.add("the nine names: the candidates are those names' rows only", n_set == n_rows and 0 < n_set < n_kind / 10, (n_set, n_rows, n_kind))
n_mixed = w.run_owner(OP, "SELECT count(*) FROM core_order_cands('Firm', 'size', %s::jsonb, NULL, false, 100000)", (J(READ[11][0]),))[0][0]
n_mixed_rows = w.run_owner(OP, "SELECT count(*) FROM order_idx WHERE kind = 'Firm' AND field = 'size' AND (s = '2' OR x = 2)")[0][0]
C.add("a set of a string and a number: the rows of either", n_mixed == n_mixed_rows > 0, (n_mixed, n_mixed_rows))


def scans(cond, f):
    """order_idx's sequential and index reads in one transaction that runs core_order_cands (the real statement it builds)"""
    with As(su, OP) as x:
        x.execute("SET LOCAL ROLE core_owner")
        Q = "SELECT coalesce(seq_scan, 0), coalesce(idx_scan, 0) FROM pg_stat_xact_user_tables WHERE relname = 'order_idx'"
        s0, i0 = x.execute(Q).fetchone()
        x.execute("SELECT count(*) FROM core_order_cands('Firm', %s, %s::jsonb, NULL, false, 100)", (f, J(cond))).fetchone()
        s1, i1 = x.execute(Q).fetchone()
    return s1 - s0, i1 - i0
sq, ix = scans(cond, "name")
C.add("the nine-name lookup reads order_idx by index, never whole", sq == 0 and ix >= 1, (sq, ix))
sq, ix = scans(READ[11][0], "size")
C.add("a string and a number: by index, never whole", sq == 0 and ix >= 1, (sq, ix))
lits = ", ".join("'%s'" % v for v in NINE)
plan = "\n".join(r[0] for r in w.run_owner(OP, "EXPLAIN SELECT o.seq, o.node FROM public.order_idx o WHERE o.kind = 'Firm' AND o.field = 'name' AND (o.s IN (" + lits + ")) ORDER BY o.seq DESC LIMIT 100"))
C.add("the set is one index read (order_idx_s)", "order_idx_s" in plan and "Seq Scan" not in plan, plan)
plan = "\n".join(r[0] for r in w.run_owner(OP, "EXPLAIN SELECT o.seq, o.node FROM public.order_idx o WHERE o.kind = 'Firm' AND o.field = 'size' AND (o.s IN ('2') OR o.x IN (2)) ORDER BY o.seq DESC LIMIT 100"))
C.add("a string and a number: order_idx_s and order_idx_x", "order_idx_s" in plan and "order_idx_x" in plan and "Seq Scan" not in plan, plan)


def ms(cond, k=15):
    t = []
    for _ in range(k):
        t0 = time.perf_counter(); w.run(OP, "SELECT count(*) FROM core_find('Firm', NULL, %s::jsonb, NULL, NULL, NULL, false, NULL, false, 100, 1000)", (J(cond),)); t.append(time.perf_counter() - t0)
    return round(sorted(t)[k // 2] * 1000, 1)
t_index = ms(cond)

# ── 1b. absent and part-filled: not read, the same records ───────────────────────────────────────────────────────────────
w.run_owner(OP, "SELECT core_order_drop(ARRAY['Firm'])")
t_scan = ms(cond)
C.add("the nine-name lookup, median of 15, lim 100: %.1f ms read from the index, %.1f ms with every record of the kind judged" % (t_index, t_scan),
      t_index < t_scan, (t_index, t_scan))
same_unread("absent")
w.run_owner(OP, "SELECT core_order_fill('Firm', 900)")
same_unread("part-filled")
fill("Firm")


# ── 0. the step writes no row on a populated database, and makes core/sql's bodies ──────────────────────────────────────────
FNS = ("core_order_eq", "core_order_items", "core_order_field", "core_order_cands")
BODIES = "SELECT p.proname, md5(p.prosrc), p.proacl::text FROM pg_proc p WHERE p.proname = ANY (%s) ORDER BY 1"
def step_writes():
    mig = open(os.path.join(REPO, "shared", "deploy", "migrations", "66.sql")).read()
    n = rows = None
    fresh = w.rows(BODIES, (list(FNS),))
    try:
        with su.transaction():
            su.execute("DROP FUNCTION core_order_eq(jsonb), core_order_items(jsonb)")
            t0 = su.execute("SELECT coalesce(sum(n_tup_ins + n_tup_upd + n_tup_del), 0) FROM pg_stat_xact_user_tables").fetchone()[0]
            su.execute(mig)
            su.execute("RESET ROLE")
            n = su.execute("SELECT coalesce(sum(n_tup_ins + n_tup_upd + n_tup_del), 0) FROM pg_stat_xact_user_tables").fetchone()[0] - t0
            rows = su.execute(BODIES, (list(FNS),)).fetchall()
            raise RuntimeError("rollback")
    except RuntimeError as e:
        if str(e) != "rollback": raise
    return n, rows == fresh and len(fresh) == 4, (fresh, rows)
nn = w.one("SELECT count(*) FROM node")
written, same, why = step_writes()
C.add("shared/deploy/migrations/66.sql run again on this database (%d nodes, a kind filled) writes no row" % nn, written == 0, written)
C.add("shared/deploy/migrations/66.sql makes the bodies and grants core/sql makes", same, why)
C.add("nobody reads the index directly", w.act(ANA, "SELECT * FROM order_idx").startswith("refused") or w.act(ANA, "SELECT * FROM order_idx") == "nothing")

finish("88_find_eq", C, "find reads a set of a listed field's values from order_idx when the kind is done; the same records; a nodata step",
       numbers={"nine_names_index_ms": t_index, "nine_names_scan_ms": t_scan, "candidates": n_set, "kind_rows": n_kind})
