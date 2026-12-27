"""core/tests/reading/order_index.py: sort_key's field entries and sort_kind (core/sql/reading/index-fields.sql) and the finds that read them.
0. It fills itself: a Type that lists fields starts a fill, core_search_drain goes on with it, and until it is done the kind is read without the index.
1. The index is what a rebuild from the records gives for every kind with an sort_kind row, after every write path: create, edit
   (value moved, field dropped, a value of another type, kind changed), a revision restored, a fill in batches with writes between them,
   a Type that adds, drops or renames a list_orders field (its kind is dropped, and starts anew when a field is left), a Type that stops being one.
   A Type counts only while the operator (core_operator() itself) wrote its current revision: a revision another wrote
   lists no field and fills nothing, and the write that brings it drops its kind.
2. core_find and core_find_sorted answer the same records with the index done as without it, and with it absent or part-filled (then
   it is not read). Without it is the same where one level down
   ({"all": [where]}: the same condition, which no top-level item bounds, so the candidates are read without the index). Several callers
   (records shared with some, in a group, in a collection), both directions, lim and scan small and large, every page through the cursor,
   inside and held_by, ended, and wheres of every bounding op over times (Z, offsets, fractions, integer epochs as written), strings,
   numbers, values of the wrong type, absent fields, a field the Type does not list, any at the top (never read from the index).
3. A where on a listed field reads only its range: the candidates are the range's rows (core_order_cands), not the kind's."""
import datetime, json, random
from lib import *

su, app = fresh_db("core_order_index"); w = World("core_order_index", su, app); C = Checks()
J = json.dumps
OP = w.one("SELECT core_operator()::text")
if OP is None:                                                   # as records/keys: name an operator when the fresh database has none
    OP = w.person(9701, J({"kind": "Person", "name": "operator"}))
    with su.transaction(): su.execute("INSERT INTO core_operator_id (id) VALUES (%s) ON CONFLICT DO NOTHING", (OP,))
ANA, BEN = w.person(9702, J({"kind": "Person", "name": "ana"})), w.person(9703, J({"kind": "Person", "name": "ben"}))
GRP = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Group", "name": "g"}),))[0][0]
SHELF = w.run(OP, "SELECT core_node_new(%s)::text", (J({"kind": "Shelf"}),))[0][0]
w.link(OP, BEN, GRP, CHANGE)
now = datetime.datetime.now(datetime.timezone.utc)
rnd = random.Random(87)


def new(caller, body): return w.run(caller, "SELECT core_node_new(%s)::text", (body if isinstance(body, str) else J(body),))[0][0]
def edit(caller, n, body):
    rev = w.one("SELECT rev FROM node WHERE id = %s", (n,))
    w.must(caller, "UPDATE node SET body = %s, rev = %s WHERE id = %s", (body if isinstance(body, str) else J(body), rev + 1, n))
def type_at(name, body):
    return w.run(OP, "SELECT id::text FROM core_node_key(%s, %s)", ("type:" + name, J(body)))[0][0]


SE = "(SELECT DISTINCT node, field, kind, seq, e, v, is_text, x FROM sort_key WHERE field <> '') se"   # the field entries, one a record whatever its keys
KEYS = "(SELECT array_agg(DISTINCT key) FROM sort_key)"
REBUILT = """SELECT r.* FROM node n, LATERAL (SELECT public.b2_json(n.body) AS r) p,
  LATERAL public.core_order_rows(n.id, n.seq, n.body, p.r, public.core_order_kind(p.r), public.core_order_fields(public.core_order_kind(p.r))) r
  WHERE public.core_order_kind(p.r) IN (SELECT f.kind FROM public.sort_kind f)"""
def index_is_part(label, written=()):
    """a part-filled kind: no row the rebuild lacks, every row of the records the fill passed (id <= upto), and of those written since"""
    with As(su, None) as x:
        x.execute("SET LOCAL ROLE core_owner")
        extra = x.execute("SELECT count(*) FROM (SELECT * FROM " + SE + " EXCEPT " + REBUILT + ") d").fetchone()[0]
        missing = x.execute("SELECT count(*) FROM (" + REBUILT + " EXCEPT SELECT * FROM " + SE + ") d "
                            "WHERE d.node <= (SELECT upto FROM sort_kind WHERE kind = d.kind) OR d.node::text = ANY (%s)", (list(written),)).fetchone()[0]
        left = x.execute("SELECT count(*) FROM (" + REBUILT + " EXCEPT SELECT * FROM " + SE + ") d").fetchone()[0]
    C.add("index = rebuild where the fill passed or a write came since: " + label, extra == 0 and missing == 0 and left > 0, (extra, missing, left))
def fill(kind, lim=1000):
    """core_order_fill to done; the batches it took"""
    k = 0
    while True:
        k += 1
        r = w.run_owner(OP, "SELECT core_order_fill(%s, %s)", (kind, lim))[0][0]
        if r is None or k > 10000: return k
def state(kind): return w.run_owner(OP, "SELECT upto IS NOT NULL, done FROM sort_kind WHERE kind = %s", (kind,))
def index_is_rebuilt(label):
    with As(su, None) as x:
        x.execute("SET LOCAL ROLE core_owner")
        extra = x.execute("SELECT count(*) FROM (SELECT * FROM " + SE + " EXCEPT " + REBUILT + ") d").fetchone()[0]
        missing = x.execute("SELECT count(*) FROM (" + REBUILT + " EXCEPT SELECT * FROM " + SE + ") d").fetchone()[0]
        total = x.execute("SELECT count(*) FROM " + SE).fetchone()[0]
    C.add("index = rebuild: " + label, extra == 0 and missing == 0, (extra, missing, total))
    return total


# ── 1. the write paths ───────────────────────────────────────────────────────────────────────────────────────────────────
ts = lambda d, fmt="%Y-%m-%dT%H:%M:%S.%fZ": (now + datetime.timedelta(days=d)).strftime(fmt)
T = type_at("Acct", {"kind": "Type", "name": "Acct", "list_orders": ["last", "sent", "label"]})
C.add("a Type at its key lists its fields", w.one("SELECT core_order_fields('Acct')") == ["label", "last", "sent"])
a1 = new(OP, {"kind": "Acct", "last": ts(-3), "sent": 7, "label": "m"})
C.add("a Type that lists fields starts a fill; until it is done, a write keeps its own entries", index_is_rebuilt("not filled yet") == 3 and state("Acct") == [(False, False)])
C.add("a fill of a kind its Type lists nothing for writes nothing", w.run_owner(OP, "SELECT core_order_fill('Nope', 10)")[0][0] == 0
      and w.one("SELECT count(*) FROM sort_kind") == 1)
fill("Acct")
C.add("a fill indexes the kind's records and marks it done", index_is_rebuilt("filled") == 3 and state("Acct") == [(True, True)])
C.add("a fill of a done kind writes nothing", w.run_owner(OP, "SELECT core_order_fill('Acct', 10)")[0][0] is None)
a2 = new(OP, {"kind": "Acct", "last": ts(-1)})
C.add("create: a record of a done kind is indexed by its write", index_is_rebuilt("create") == 6)
edit(OP, a1, {"kind": "Acct", "last": ts(-10), "label": 5})
index_is_rebuilt("edit: a value moved, a field dropped, a value of another type")
edit(OP, a1, {"kind": "Other", "last": ts(-10)})
C.add("edit: a record whose kind changed leaves the kind's rows", index_is_rebuilt("kind changed") == 3)
edit(OP, a1, {"kind": "Acct", "last": ts(-11), "sent": 1})
index_is_rebuilt("a revision written back")
pre = new(OP, {"kind": "Late", "at2": ts(-1)})                   # a record of a kind whose Type comes later
T2 = type_at("Late", {"kind": "Type", "name": "Late", "list_orders": ["at2"]})
index_is_part("a Type made after its records")
C.add("a Type made after its records waits for a fill", state("Late") == [(False, False)])
fill("Late")
C.add("a fill indexes the records written before their Type", index_is_rebuilt("Late filled") == 7)
edit(OP, T2, {"kind": "Type", "name": "Late", "list_orders": []})
C.add("a Type that drops its fields drops its kind's rows and fill", index_is_rebuilt("Type dropped fields") == 6 and state("Late") == [])
edit(OP, T2, {"kind": "Type", "name": "Late", "list_orders": ["at2", "nope", 3, "bad name"]})
fill("Late")
C.add("a Type that lists a field again: filled anew", index_is_rebuilt("Type lists a field again (and some that are no field names)") == 8)
edit(OP, T2, {"kind": "Type", "name": "Late", "list_orders": ["at2", "at3"]})
index_is_part("a Type that adds a field")
C.add("a Type that adds a field: its kind's entries go and it is filled anew", w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE kind = 'Late'")[0][0] == 0
      and state("Late") == [(False, False)])
fill("Late")
edit(OP, T2, {"kind": "Type", "name": "Late", "list_orders": ["at2", "at3"], "note": "another field of the Type"})
C.add("a Type written again with the same list keeps its kind's index", index_is_rebuilt("the same list") == 8 and state("Late") == [(True, True)])
edit(OP, T2, {"kind": "Type", "name": "Renamed", "list_orders": ["at2"]})
C.add("a Type that leaves its key's name: its old kind's rows go", index_is_rebuilt("Type renamed") == 6
      and w.one("SELECT core_order_fields('Late')") == [] and state("Late") == [])
odd = new(OP, '{"kind": "Acct", "last": "' + ts(-2) + '", "last": "' + ts(-4) + '", "sent": 1e1}')   # a key twice; 1e1 as written
index_is_rebuilt("a key twice, a number in an exponent")
fake = new(ANA, {"kind": "Type", "name": "Acct", "list_orders": ["x"]})   # not at the operator's key: not the Type
C.add("a Type body anywhere else changes nothing", w.one("SELECT core_order_fields('Acct')") == ["label", "last", "sent"])
index_is_rebuilt("a Type body off the key")
# only the operator's own revision of a Type counts (node.by = core_operator())
T3 = type_at("Card", {"kind": "Type", "name": "Card", "list_orders": ["due"]})
c1 = new(OP, {"kind": "Card", "due": ts(2)})
fill("Card")
C.add("the operator's Type: its kind fills", state("Card") == [(True, True)] and w.one("SELECT core_order_fields('Card')") == ["due"])
w.link(OP, BEN, T3, CHANGE)                                         # a person with change on the Type, not the operator
edit(BEN, T3, {"kind": "Type", "name": "Card", "list_orders": ["due"]})   # the same list: the writer alone changes
C.add("a revision another wrote drops its kind and lists no field", state("Card") == []
      and w.one("SELECT core_order_fields('Card')") == [] and w.run_owner(OP, "SELECT core_order_fill('Card', 10)")[0][0] == 0
      and state("Card") == [])
new(OP, {"kind": "Card", "due": ts(3)})
C.add("records written meanwhile make no entries", w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE kind = 'Card'")[0][0] == 0)
edit(OP, T3, {"kind": "Type", "name": "Card", "list_orders": ["due", "label"]})
fill("Card")
C.add("the operator writes it again: it lists its fields and fills anew", state("Card") == [(True, True)]
      and w.one("SELECT core_order_fields('Card')") == ["due", "label"])
index_is_rebuilt("the operator's Type again")
w.run_owner(OP, "SELECT core_order_drop(ARRAY['Card'])")                  # the checks below count Acct's entries alone

# ── 2. the same answers with the index as without it ─────────────────────────────────────────────────────────────────────
recs = []
for i in range(700):
    who = rnd.choice([OP, OP, ANA, BEN])
    b = {"kind": "Acct", "n": i}
    r = rnd.random()
    if r < 0.6: b["last"] = ts(rnd.uniform(-40, 10))
    elif r < 0.7: b["last"] = ts(rnd.uniform(-40, 10), "%Y-%m-%dT%H:%M:%S+02:00")
    elif r < 0.75: b["last"] = int((now + datetime.timedelta(days=rnd.uniform(-40, 10))).timestamp())
    elif r < 0.8: b["last"] = "soon"
    elif r < 0.83: b["last"] = None
    if rnd.random() < 0.8: b["sent"] = rnd.choice([0, 1, 2, 5, 5.5, 9, 12, "7", True])
    if rnd.random() < 0.5: b["label"] = rnd.choice(["a", "b", "ba", "c", "Z", "é"])
    if rnd.random() < 0.3: b["free"] = ts(rnd.uniform(-40, 10))
    n = new(who, b); recs.append(n)
    g = rnd.random()
    if who == OP and g < 0.3: w.link(OP, ANA, n, rnd.choice([SEE, CHANGE]))
    if who == OP and rnd.random() < 0.1: w.link(OP, GRP, n, SEE)
    if who == OP and rnd.random() < 0.2: w.link(OP, n, SHELF, IN)
for n in rnd.sample(recs, 40):
    by = w.one("SELECT by::text FROM node WHERE id = %s", (n,))
    try: w.run(by, "SELECT core_end(%s, 'test')", (n,))
    except Exception: pass
index_is_rebuilt("700 records by three writers")

# a fill in batches, writes between them (records past and before its place), then done
w.run_owner(OP, "SELECT core_order_drop(ARRAY['Acct'])")
C.add("dropped: no rows, no fill", index_is_rebuilt("dropped") == 0 and state("Acct") == [])
first = w.run_owner(OP, "SELECT core_order_fill('Acct', 100)")[0][0]
C.add("one batch: part-filled, not done", first is not None and first > 0 and state("Acct") == [(True, False)])
index_is_part("part-filled: one batch")
pos = w.run_owner(OP, "SELECT upto::text FROM sort_kind WHERE kind = 'Acct'")[0][0]
before = [n for n in recs if n <= pos][:5]; after = [n for n in recs if n > pos][:5]
edited = []
for n in before + after:
    b = json.loads(w.one("SELECT body FROM node WHERE id = %s", (n,))); b["last"] = ts(rnd.uniform(-40, 10)); b["sent"] = rnd.choice([1, 9])
    try: edit(w.one("SELECT by::text FROM node WHERE id = %s", (n,)), n, b); edited.append(n)
    except Exception: pass
late = new(OP, {"kind": "Acct", "last": ts(-2), "sent": 6})
C.add("part-filled: records before and past the fill's place edited", len([n for n in edited if n > pos]) >= 3 and len([n for n in edited if n <= pos]) >= 3, (len(edited), pos))
index_is_part("part-filled, then records before and past its place edited, one made", edited + [late])
C.add("part-filled: find does not read the index", w.one("SELECT core_order_field('Acct', %s::jsonb)", (J({"all": [{"path": "record.last", "op": "past"}]}),)) is None)
n0 = after[0]
with As(w.app, w.one("SELECT by::text FROM node WHERE id = %s", (n0,))) as x:   # a write of the kind open: the fill yields, the write does not wait
    rv = w.one("SELECT rev FROM node WHERE id = %s", (n0,))
    x.execute("UPDATE node SET body = %s, rev = %s WHERE id = %s", (J({"kind": "Acct", "last": ts(-6), "sent": 3}), rv + 1, n0))
    C.add("a fill batch while a write of its kind is open yields (0, no wait)", w.run_owner(OP, "SELECT core_order_fill('Acct', 100)")[0][0] == 0)
fill("Acct", 150)
C.add("the fill resumed to done", state("Acct") == [(True, True)])
index_is_rebuilt("filled to done in batches, with writes between them")


def page_all(caller, fn, kind, cond, inside, held, hk, ended, up, lim, scan):
    out, below, guard = [], None, 0
    while guard < 500:
        guard += 1
        rows = w.run(caller, "SELECT id::text, seq FROM %s(%%s, NULL, %%s::jsonb, %%s, %%s, %%s, %%s, %%s, %%s, %%s, %%s)" % fn,
                     (kind, J(cond), inside, held, hk, ended, below, up, lim, scan))
        out += [r[0] for r in rows if r[0]]
        if not rows: break
        nxt = rows[-1][1]
        if rows[-1][0] is not None and len([r for r in rows if r[0]]) < lim: break
        if nxt == below: break
        below = nxt
    return out


def sorted_all(caller, kind, cond, ended, up, f):
    return [r[0] for r in w.run(caller, "SELECT id::text FROM core_find_sorted(%s, NULL, %s::jsonb, NULL, NULL, NULL, %s, %s, NULL, NULL, NULL, NULL, %s, 5000, 5000)",
                                (kind, J(cond), ended, f, up))]


D = lambda d: ts(d)
WHERES = [
    {"all": [{"path": "record.last", "op": "past"}, {"path": "record.sent", "op": "ge", "value": 5},
             {"path": "record.last", "op": "past_within", "value": 14 * 86400}, {"path": "record.last", "op": "lt", "value": D(-7)}]},
    {"all": [{"path": "record.last", "op": "past"}]},
    {"all": [{"path": "record.last", "op": "future"}]},
    {"all": [{"path": "record.last", "op": "future_within", "value": 3 * 86400}]},
    {"all": [{"path": "record.last", "op": "past_within", "value": 86400.5}]},
    {"all": [{"path": "record.last", "op": "gt", "value": D(-20)}, {"path": "record.last", "op": "le", "value": D(-5)}]},
    {"all": [{"path": "record.last", "op": "ge", "value": int((now - datetime.timedelta(days=9)).timestamp())}]},
    {"all": [{"path": "record.sent", "op": "gt", "value": 4}]},
    {"all": [{"path": "record.sent", "op": "le", "value": 5.5}, {"path": "record.label", "op": "ge", "value": "b"}]},
    {"all": [{"path": "record.label", "op": "lt", "value": "c"}]},
    {"all": [{"path": "record.label", "op": "lt", "value": True}]},
    {"all": [{"path": "record.free", "op": "past"}]},                                   # not listed: read without the index
    {"any": [{"path": "record.last", "op": "past"}, {"path": "record.sent", "op": "gt", "value": 8}]},   # any: read without the index
    {"all": [{"path": "record.nope", "op": "past"}]},
    {"all": [{"any": [{"path": "record.last", "op": "past"}]}, {"path": "record.sent", "op": "ge", "value": 1}]},
]
diffs, compared, used = [], 0, 0
for cond in WHERES:
    used += 1 if w.one("SELECT core_order_field('Acct', %s::jsonb)", (J(cond),)) else 0
    for caller in (OP, ANA, BEN):
        for up in (False, True):
            for lim, scan in (((1, 3), (7, 20), (50, 1000), (1000, 1000)) if cond is WHERES[0] else ((7, 20), (1000, 1000))):
                for inside, held, hk, ended in ((None, None, None, False), (None, None, None, True), (None, GRP, 2, False), (SHELF, None, None, False)):
                    if held and caller == ANA: continue
                    a = page_all(caller, "core_find", "Acct", cond, inside, held, hk, ended, up, lim, scan)
                    b = page_all(caller, "core_find", "Acct", {"all": [cond]}, inside, held, hk, ended, up, lim, scan)
                    compared += 1
                    if a != b: diffs.append((cond, caller, up, lim, scan, held, ended, len(a), len(b)))
        for f in ("last", "sent", None):
            for up in (False, True):
                a, b = sorted_all(caller, "Acct", cond, False, up, f), sorted_all(caller, "Acct", {"all": [cond]}, False, up, f)
                compared += 1
                if a != b: diffs.append(("sorted", cond, caller, up, f, len(a), len(b)))
C.add("the wheres that bound a listed field at the top read the index (the others do not)", used == 11, used)
C.add("core_find and core_find_sorted: the same records, pages and order with the index as without it (%d reads)" % compared, not diffs, diffs[:3])


def same_unread(label):
    """with the kind not done: no where reads the index, and the answers are the reference's"""
    d, k, u = [], 0, 0
    for cond in WHERES:
        u += 1 if w.one("SELECT core_order_field('Acct', %s::jsonb)", (J(cond),)) else 0
        for caller in (OP, ANA):
            for up in (False, True):
                a = page_all(caller, "core_find", "Acct", cond, None, None, None, False, up, 7, 20)
                b = page_all(caller, "core_find", "Acct", {"all": [cond]}, None, None, None, False, up, 7, 20)
                k += 1
                if a != b: d.append((cond, caller, up, len(a), len(b)))
            a, b = sorted_all(caller, "Acct", cond, False, True, "last"), sorted_all(caller, "Acct", {"all": [cond]}, False, True, "last")
            k += 1
            if a != b: d.append(("sorted", cond, caller, len(a), len(b)))
    C.add("index %s: not read, the same records (%d reads)" % (label, k), u == 0 and not d, (u, d[:3]))
w.run_owner(OP, "SELECT core_order_drop(ARRAY['Acct'])")
same_unread("absent")
w.run_owner(OP, "SELECT core_order_fill('Acct', 300)")
same_unread("part-filled")
fill("Acct")

# ── 3. only the range is read ────────────────────────────────────────────────────────────────────────────────────────────
cond = WHERES[0]
n_range = w.run_owner(OP, "SELECT count(*) FROM core_order_cands(" + KEYS + ", 'Acct', 'last', %s::jsonb, NULL, false, 100000)", (J(cond),))[0][0]
n_kind = w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE kind = 'Acct' AND field = 'last'")[0][0]
C.add("records gone quiet: the candidates are the range's rows only", 0 < n_range < n_kind / 4, (n_range, n_kind))
plan = "\n".join(r[0] for r in w.run_owner(OP, "EXPLAIN SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = '" + OP + "' AND o.kind = 'Acct' AND o.field = 'last' AND o.state = 0 AND o.v IS NOT NULL AND o.e IS NOT NULL AND coalesce(o.e, 0) <= 1 AND coalesce(o.e, 0) >= 0"))
C.add("the range is one index read", "sort_key_o" in plan, plan)
C.add("nobody reads the index directly", w.act(ANA, "SELECT * FROM sort_key").startswith("refused") or w.act(ANA, "SELECT * FROM sort_key") == "nothing")

# ── 4. it fills itself ──────────────────────────────────────────────────────────────────────────────
drain = lambda ms: w.run(None, "SELECT queued FROM core_search_drain(200, %s)", (ms,))
T5 = type_at("Self", {"kind": "Type", "name": "Self"})
for i in range(1200): new(OP, {"kind": "Self", "at": ts(-i)})
edit(OP, T5, {"kind": "Type", "name": "Self", "list_orders": ["at"]})
C.add("a list on a kind that has records: it waits, and is read without the index", state("Self") == [(False, False)]
      and w.run_owner(OP, "SELECT complete FROM core_prepared() WHERE name = 'sort_key'")[0][0] is False)
drain(0)
C.add("no time for it: nothing is filled", state("Self") == [(False, False)])
n = 0
while state("Self") != [(True, True)] and n < 50: drain(150); n += 1
C.add("the drain that runs all the time fills it", state("Self") == [(True, True)] and index_is_rebuilt("filled by the drain") > 1200, n)
C.add("and says it is complete", w.run_owner(OP, "SELECT complete FROM core_prepared() WHERE name = 'sort_key'")[0][0] is True)
before = w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE node = %s", (a1,))[0][0]
edit(OP, a1, {"kind": "Acct", "last": ts(-9), "sent": 70})
C.add("a write keeps a filled kind", index_is_rebuilt("a write of a filled kind") > 0 and before > 0
      and w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE node = %s", (a1,))[0][0] == 3, before)
fk = w.one("SELECT count(*) FROM pg_constraint WHERE conrelid = 'sort_key'::regclass AND contype = 'f'")
C.add("sort_key has no key into node", fk == 0, fk)
gone = new(OP, {"kind": "Acct", "last": ts(-3), "sent": 3})
n_gone = w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE node = %s", (gone,))[0][0]
with su.transaction():                                           # as core_erase_self deletes (records/erase.sql): its links, facts, then the node
    su.execute("SELECT set_config('core.caller', %s, true)", (OP,))   # erase runs as its caller (core_caller()), so link_guard passes
    for q in ("ALTER TABLE fact DISABLE TRIGGER fact_no_change", "ALTER TABLE link DISABLE TRIGGER link_last_change", "ALTER TABLE link DISABLE TRIGGER link_rights",
              "DELETE FROM link WHERE src = '%s' OR dst = '%s'" % (gone, gone), "DELETE FROM fact WHERE node = '%s'" % gone,
              "DELETE FROM search_idx WHERE node = '%s'" % gone, "DELETE FROM meter WHERE node = '%s'" % gone, "DELETE FROM node WHERE id = '%s'" % gone,
              "ALTER TABLE link ENABLE TRIGGER link_rights", "ALTER TABLE link ENABLE TRIGGER link_last_change", "ALTER TABLE fact ENABLE TRIGGER fact_no_change"):
        su.execute(q)
C.add("a record deleted takes its entries with it (node_order_idx on delete)", n_gone > 0
      and w.run_owner(OP, "SELECT count(*) FROM " + SE + " WHERE node = %s", (gone,))[0][0] == 0, n_gone)
# an orphan entry (its node gone with no delete trigger run: a TRUNCATE or a replica-mode restore) is never a candidate nor an answer,
# and shared/deploy/run/verify's check counts it
ORPHAN = "00000000-0000-4000-8000-00000000f00d"
oc = {"all": [{"path": "record.last", "op": "past"}]}
with su.transaction():
    su.execute("INSERT INTO sort_key (key, node, field, kind, seq, e, v, is_text) VALUES (%s, %s, 'last', 'Acct', (SELECT max(seq) + 1 FROM node), extract(epoch FROM now()) - 60, 'x', true)", (OP, ORPHAN))
C.add("verify's check counts the orphan entry", w.run_owner(OP, "SELECT core_order_idx_check()")[0][0] == 1)
cands = [r[0] for r in w.run_owner(OP, "SELECT node::text FROM core_order_cands(" + KEYS + ", 'Acct', 'last', %s::jsonb, NULL, false, 100000)", (J(oc),))]
C.add("the orphan entry is not a candidate", ORPHAN not in cands and len(cands) > 0, len(cands))
C.add("the orphan entry is in no answer (find, sorted find, both ways)",
      all(ORPHAN not in page_all(OP, "core_find", "Acct", oc, None, None, None, False, up, 50, 200) and ORPHAN not in sorted_all(OP, "Acct", oc, False, up, "last") for up in (False, True)))
with su.transaction(): su.execute("DELETE FROM sort_key WHERE node = %s", (ORPHAN,))
C.add("verify's check is 0 with no orphan", w.run_owner(OP, "SELECT core_order_idx_check()")[0][0] == 0)

# ── 5. a Type changes while some record has no head yet (the head fill runs): the dropped field leaves no entry behind ─────────────
T6 = type_at("Lone", {"kind": "Type", "name": "Lone", "list_orders": ["a"]}); fill("Lone")
lone = new(OP, {"kind": "Lone", "a": 1, "b": 2})
with su.transaction():
    su.execute("DELETE FROM core_setting WHERE key = 'node_head_filled'"); su.execute("DELETE FROM node_head WHERE node = %s", (lone,))
edit(OP, T6, {"kind": "Type", "name": "Lone", "list_orders": ["b"]})
left_a = w.one("SELECT count(*) FROM sort_key WHERE node = %s AND field = 'a'", (lone,))
su.execute("SELECT core_head_fill_start()")
for _ in range(2): w.run_owner(None, "SELECT core_head_fill_more(0)")     # a call with no time left writes a batch; the next one reaches the end
su.execute("SELECT core_head_fill_stop()")
fill("Lone")
C.add("a Type change before every record has its head: the dropped field's entries go, and after the fill nothing is stale",
      left_a == 0 and w.one("SELECT core_heads_filled()") and w.one("SELECT count(*) FROM sort_key WHERE node = %s AND field = 'a'", (lone,)) == 0
      and w.one("SELECT count(*) FROM sort_key WHERE node = %s AND field = 'b'", (lone,)) > 0 and w.run_owner(OP, "SELECT core_order_idx_check()")[0][0] == 0,
      (left_a, w.one("SELECT core_heads_filled()")))

finish("order_index", C, "sort_key fills itself, is kept for filled kinds and equals a rebuild; finds read the range only when done, same records")
