"""84_land_one_read.py · a landing with several refuse-mode kinds reads the records once (schema step 61, core/sql/21-b2-rules.sql
b2_land_kinds). Differential: the step-60 body, kept here as old_land_kinds, and today's answer the same on random kinds, records and
scopes, accepted or refused, word for word; where several kinds have a miss, today's names the first by name, in the old body's words
for that kind. And the reading: as many passes over node for five kinds as for one, none when no kind is in refuse mode, and none at all once
every node has its node_head row (step 103)."""
import json, random
from lib import *

w = World("core_land_read"); C = Checks(); J = json.dumps; R = random.Random(61)
A = w.person(1, J({"kind": "Person", "name": "Ana"})); B = w.person(2, J({"kind": "Person", "name": "Ben"}))
w.mk(A, "INSERT INTO node (id, body) VALUES (%s, %s)", (ALL, "all"))
def mk(who, body): return str(w.run(who, "SELECT core_node_new(%s)", (body if isinstance(body, str) else J(body),))[0][0])
def setup(name, v, *decls):
    s = mk(A, {"kind": "Setup", "name": name, "version": v, "shape": "Setup/1"})
    for d in decls: w.link(A, mk(A, d), s, IN)
    return s
K2 = lambda name, mode, fields, **kw: dict({"kind": "Kind", "name": name, "shape": "Kind/2", "mode": mode, "fields": fields}, **kw)

# the step-60 check, in its own words: the loop alone, over the kinds the landing under test has just put in landed_kind
w.su.execute("""CREATE FUNCTION old_land_kinds(sc uuid, st uuid, only_kind text) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $f$
DECLARE d record; cnt bigint; vis bigint; ids uuid[];
BEGIN
  FOR d IN SELECT lk.kname, lk.spec FROM public.landed_kind lk
           WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = only_kind LOOP
    SELECT count(*), count(*) FILTER (WHERE public.core_may_see(n.id)),
           (array_agg(n.id ORDER BY n.id) FILTER (WHERE public.core_may_see(n.id)))[1:5] INTO cnt, vis, ids FROM public.node n
      WHERE public.b2_json(n.body)->>'kind' = d.kname
        AND (sc = '00000000-0000-0000-0000-000000000001'
             OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
        AND (cardinality(public.b2_shape(public.b2_json(n.body), d.spec, public.b2_json(n.body))) > 0
             OR EXISTS (SELECT 1 FROM jsonb_object_keys(public.b2_json(n.body)) f
                        WHERE f NOT IN ('kind', 'shape') AND NOT (d.spec->'fields') ? f));
    IF cnt > 0 THEN
      RETURN format('kind %s: nodes in this scope miss it (%s you may see: %s); land it in warn mode until none do', d.kname, vis,
        coalesce(ids, '{}'));
    END IF;
  END LOOP;
  RETURN NULL;
END$f$;
ALTER FUNCTION old_land_kinds(uuid, uuid, text) OWNER TO core_owner""")

NAMES = ["Ant", "Bee", "Cat", "Dog", "Elk", "Fox"]
def value(): return R.choice(["x", "longer text", 5, True, None, ["a"], {"b": 1}, "red"])
def record(k):
    if R.random() < 0.06: return R.choice(["plain text about %s" % k, '{"kind": "%s", broken' % k, '["%s"]' % k, '{"kind": ["%s"]}' % k, "{}"])
    b = {"kind": k}
    for f in ("a", "b", "c", "shape"):
        if R.random() < (0.45 if f != "shape" else 0.1): b[f] = value()
    return b
def spec():
    f = {}
    for n in ("a", "b", "c"):
        if R.random() < 0.8:
            d = {}
            if R.random() < 0.25: d["type"] = R.choice(["string", "number", "boolean", "object", "array"])
            if R.random() < 0.2: d["max"] = 4
            if R.random() < 0.15: d["values"] = ["red", "x", 5]
            if R.random() < 0.15: d["required"] = True
            f[n] = d
    return f
EASY = {"a": {}, "b": {}, "c": {}}
scopes = [mk(A, {"kind": "Collection", "name": "s%d" % i}) for i in range(3)]
for i in range(260):
    who = B if R.random() < 0.35 else A                # Ben's records, which Ana may not see, still refuse her
    n = mk(who, record(R.choice(NAMES)))
    if who == A and R.random() < 0.6: w.run(A, "INSERT INTO link (src, dst, kind) VALUES (%s, %s, 5)", (n, R.choice(scopes)))

ver = 0; same = 0; refused = 0; accepted = 0; several = 0; wrong = []
def trial(sc, decls):
    """one landing tried and undone: today's words, and each refuse kind's words from the old check, on the same rows"""
    global ver, same, refused, accepted, several
    ver += 1; st = setup("pkg", ver, *decls)
    got = None
    try:
        with As(w.app, A) as x: x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (sc, st)); raise KeyboardInterrupt
    except KeyboardInterrupt: pass                      # it was accepted: the transaction is undone
    except psycopg.Error as e: got = str(e).split("\n")[0]; code = e.sqlstate
    olds = {}
    try:
        with w.su.transaction():
            for d in decls:
                w.su.execute("INSERT INTO landed_kind (scope, kname, fields, frozen, setup, spec, mode) VALUES (%s, %s, %s, false, %s, %s, %s)",
                             (sc, d["name"], list(d["fields"]), st, J({k: v for k, v in d.items() if k not in ("kind", "name", "shape", "mode")}), d["mode"]))
            w.su.execute("SELECT set_config('core.caller', %s, true)", (A,))
            for d in decls:
                t = w.su.execute("SELECT old_land_kinds(%s, %s, %s)", (sc, st, d["name"])).fetchone()[0]
                if t: olds[d["name"]] = t
            raise KeyboardInterrupt
    except KeyboardInterrupt: pass
    want = olds[min(olds)] if olds else None
    if got == want and (got is None or code == "23514"): same += 1
    else: wrong.append((sc, [d["name"] for d in decls], got, want))
    refused += got is not None; accepted += got is None; several += len(olds) > 1
for t in range(240):
    sc = R.choice([ALL] + scopes)
    picks = R.sample(NAMES + ["Gnu", "Hen"], R.randint(1, 6))
    ds = []
    for k in picks:
        f = EASY if R.random() < 0.75 else spec()
        kw = {"moves": {"field": "a", "start": ["x"], "to": {}}} if "a" in f and R.random() < 0.15 else {}
        ds.append(K2(k, "refuse" if R.random() < 0.8 else "warn", f, **kw))
    trial(sc, ds)
C.add("1 the same landings are accepted and refused as before, with the same words, count and ids", not wrong, wrong[:2])
C.add("1 ...with both answers, and several kinds missing at once, among them", refused > 30 and accepted > 30 and several > 10, (same, refused, accepted, several))

ids = {}
for k in ("Bee2", "Ant2"): ids[k] = mk(A, {"kind": k, "extra": 1})
def land(sc, st):
    try:
        with As(w.app, A) as x: x.execute("INSERT INTO link (src, dst, kind) VALUES (%s, %s, 110)", (sc, st))
        return "done"
    except psycopg.Error as e: return str(e).split("\n")[0]
r = land(ALL, setup("two", 1, K2("Bee2", "refuse", {}), K2("Ant2", "refuse", {})))
C.add("2 two kinds with a miss in one landing: refused, naming the first by name and its record alone",
      r == "kind Ant2: nodes in this scope miss it (1 you may see: {%s}); land it in warn mode until none do" % ids["Ant2"], r)

def passes(mode, kinds, heads=True):
    """how often node was read whole by a landing of that many kinds, undone. heads False: as if no node had its node_head row yet"""
    global ver
    ver += 1; st = setup("many %s %d %s" % (mode, kinds, heads), ver, *[K2("Q%d" % i, mode, {}) for i in range(kinds)])
    with w.su.transaction(force_rollback=True):
        w.su.execute("SELECT set_config('core.caller', %s, true)", (A,))
        if not heads: w.su.execute("DELETE FROM node_head")
        q = "SELECT coalesce(sum(seq_scan), 0) FROM pg_stat_xact_user_tables WHERE relid = 'public.node'::regclass"
        a = w.su.execute(q).fetchone()[0]
        w.su.execute("SELECT b2_land_kinds(%s, %s, NULL, 'five')", (ALL, st))
        return int(w.su.execute(q).fetchone()[0] - a)
for t in ("node", "link", "node_head"): w.su.execute("ANALYZE " + t)
base, one, five = (passes(m, n, heads=False) for m, n in (("warn", 5), ("refuse", 1), ("refuse", 5)))
C.add("3 no node_head rows: five refuse-mode kinds read node whole as often as one kind does: the records once, and at most once more to ask whether any record has no head",
      1 <= five - base <= 2 and one == five, (base, one, five))
base, one, five = (passes(m, n) for m, n in (("warn", 5), ("refuse", 1), ("refuse", 5)))
C.add("3 every node with its node_head row (step 103): the kinds' records are found by it, and no landing reads node whole", (base, one, five) == (0, 0, 0), (base, one, five))
finish("84_land_one_read", C, "a landing reads the records once: %d landings as the step-60 check, %d refused, %d accepted" % (same, refused, accepted))
