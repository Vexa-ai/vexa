"""core/tests/82_find_where.py: core_find re-bodied for speed (schema step 60) answers exactly what the step-59 body answered, and
core_when_rec, which reads a where off a record parsed once, answers what core_when does. The step-59 body is created here as
core_find_ref (this test's database only) and both are read page by page with the cursor, the scan's own cursor (id NULL) among the
rows compared: several callers, both directions, lim 1..1000, scan 3..1000, ended, inside, held_by, words, wheres of every operator
(nested, over missing, null, nested and array fields, 1e3 as written), expired grants, and records whose text starts with { but is no
jsonb. core_when_rec also runs over 4,000 made-up records and wheres beside core_when."""
import json, os, random, time
import psycopg
from lib import *

REF = r"""CREATE OR REPLACE FUNCTION public.core_find_ref(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[]; rs bigint[];
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
    ks := ks || ARRAY(SELECT DISTINCT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (ks)
                        AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                                      AND (a.until IS NULL OR a.until > now())));
  END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO rid, rs FROM (
    SELECT c.x, c.s, c.i FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a, public.node v
     WHERE a.id = c.x AND v.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(v.body) IS NOT NULL THEN v.body::json END), cond, now()))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
     ORDER BY c.i LIMIT lim) z;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;"""
random.seed(60)
w = World("core_find_where"); C = Checks()
w.su.execute("SET ROLE core_owner"); w.su.execute(REF)
w.su.execute("REVOKE ALL ON FUNCTION core_find_ref(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int) FROM PUBLIC; "
             "GRANT EXECUTE ON FUNCTION core_find_ref(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int) TO core_app"); w.su.execute("RESET ROLE")
A, B, X = (w.person(9900 + i, "person %d" % i) for i in range(3))
NOW = time.time()
def iso(d): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + d))
ATS = [iso(-86400), iso(86400), iso(30 * 86400), iso(-30 * 86400), "2026-11-02T10:00:00+02:00", "2026-11-02T10:00:60Z", "not a time", 1000, None, int(NOW) + 500, {"a": 1}, ["x"], "absent"]
def rec(i):
    at = ATS[i % len(ATS)]; d = {"kind": "Meeting", "title": "word%d alpha" % (i % 5), "n": i % 4, "status": ["live", "done", "planned", None][i % 4],
                                "deep": {"a": [i % 3, {"b": "x%d" % (i % 2)}]}, "tags": ["t%d" % (i % 3), i % 2], "ok": bool(i % 2)}
    if at != "absent": d["started_at"] = at
    t = json.dumps(d)
    return t.replace('"n": 1,', '"n": 1.0,').replace('"started_at": 1000', '"started_at": 1e3') if i % 2 else t
mine = [r[0] for r in w.run(A, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b", ([rec(i) for i in range(300)],))]
for n in mine[::9]: w.run(A, "SELECT core_end(%s, 'test')", (n,))
theirs = [r[0] for r in w.run(B, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b", ([rec(1000 + i) for i in range(120)],))]
w.must(B, "INSERT INTO link (src, dst, kind, until) SELECT %s, d, 2, CASE WHEN o %% 3 = 0 THEN now() + interval '1 second' END FROM unnest(%s::uuid[]) WITH ORDINALITY u(d, o)", (A, theirs))
G = w.run(A, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Group", "name": "g"}),))[0][0]
w.link(A, G, G, SEE); w.join(A, B, G)
for n in mine[::5]: w.link(A, G, n, SEE)
F = w.run(A, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Folder", "name": "f"}),))[0][0]
for n in mine[::4]: w.link(A, n, F, IN)
time.sleep(1.5)                                                                          # a third of B's grants to A have ended

leaf = lambda p, op, *v: dict({"path": "record." + p, "op": op}, **({"value": v[0]} if v else {}))
one = lambda *a: {"all": [leaf(*a)]}
WHERES = [None, {}, one("status", "in", ["live", "planned", "x"]), one("status", "eq", None), one("status", "ne", "live"), one("n", "eq", 1), one("n", "in", [1, 2.0]),
          one("n", "in", [True, "1"]), one("n", "ge", 2), one("title", "starts_with", "word1"), one("title", "contains", "alpha"), one("title", "lt", "word3"),
          one("tags", "contains", 1), one("tags", "in", [["t0", 0], "t0"]), one("deep.a.1.b", "eq", "x1"), one("deep.a.0", "lt", 2), one("deep", "eq", {"a": [0, {"b": "x0"}]}),
          one("deep.nope", "missing"), one("started_at", "exists"), one("started_at", "missing"), one("started_at", "past"), one("started_at", "future"),
          one("started_at", "past_within", 172800), one("started_at", "future_within", 1209600), one("ok", "eq", True), one("ok", "eq", 1),
          {"any": [leaf("n", "eq", 3), {"all": [leaf("status", "in", ["live"]), leaf("started_at", "past")]}]},
          {"all": [{"any": [leaf("status", "eq", "done"), leaf("tags.0", "eq", "t2")]}, leaf("n", "le", 2)]}, one("nope", "eq", 1), one("domain", "in", ["no%d" % i for i in range(20)])]
SQL = "SELECT id, seq FROM %s(%%s, %%s, %%s::jsonb, %%s, %%s, %%s, %%s, %%s, %%s, %%s, %%s)"
def pages(fn, who, kind, words, cond, inside, held, hk, ended, up, lim, scan):
    out, cur = [], None
    for _ in range(400):
        got = w.run(who, SQL % fn, (kind, words, None if cond is None else json.dumps(cond), inside, held, hk, ended, cur, up, lim, scan)); out.append(got)
        if not got or (got[-1][0] is not None and len(got) < lim): break
        cur = got[-1][1]
    return out
tot, rows, scans, diff = 0, 0, 0, []
def same(*a):
    global tot, rows, scans
    x, y = pages("core_find", *a), pages("core_find_ref", *a)
    tot += 1; rows += sum(1 for p in x for r in p if r[0]); scans += sum(1 for p in x for r in p if not r[0])
    if x != y: diff.append(a)
for who in (A, B, X):
    for k, cond in enumerate(WHERES):
        if who == X and k % 6: continue
        for up in (False, True):
            for ended in (False, True):
                for lim, scan in ((7, 50), (50, 1000), (1000, 1000)) + (((1, 1000), (20, 20)) if k % 6 == 0 else ()): same(who, "Meeting", None, cond, None, None, None, ended, up, lim, scan)
            same(who, "Meeting", "word1", cond, None, None, None, False, up, 7, 30); same(who, None, None, cond, None, None, None, False, up, 50, 100)
            same(who, "Meeting", None, cond, None, G, None, False, up, 7, 40); same(who, "Meeting", None, cond, None, G, 3, True, up, 7, 40)
            same(who, None, None, cond, F, None, None, False, up, 7, 25); same(who, "Meeting", None, cond, None, None, None, False, up, 2, 3 if k % 6 == 0 else 30)
C.add("1 core_find answers what the step-59 body answered, page by page with the scan's cursors, in %d queries (%d rows, %d scan cursors)" % (tot, rows, scans),
      not diff and rows > 10000 and scans > 500, diff[:3])
bad = [w.run(A, "SELECT core_node_new(%s)::text", (t,))[0][0] for t in ('{"kind": "Meeting", "n": 1, "z": "\\u0000"}', '{not json at all', '  {"kind": "Meeting", "n": 1}', '\n{"kind": "Meeting", "n": 1}', 'plain')]
n0 = len(diff)
for cond in WHERES:
    for up in (False, True):
        for lim in (7, 1000): same(A, None, None, cond, None, None, None, True, up, lim, 1000); same(A, "Meeting", None, cond, None, None, None, False, up, lim, 60)
C.add("2 the same with records whose text starts with { and is no jsonb among them", len(diff) == n0
      and w.one("SELECT count(*) FROM node WHERE id = ANY (%s::uuid[]) AND left(body, 1) = '{' AND NOT pg_input_is_valid(body, 'jsonb')", (bad,)) == 2, diff[n0:][:3])

# core_when_rec beside core_when, over made-up records and wheres
lit = lambda d=0: random.choice([0, 1, 1.0, 2, -3, 1.5, "", "a", "ab", "1", True, False, None, ATS[0], ATS[1], ATS[4], ATS[5]] + ([[lit(1) for _ in range(random.randint(0, 3))], {"a": lit(1)}] if d < 1 else []))
def made(): return {k: lit() for k in random.sample(["a", "b", "c", "d"], random.randint(0, 4))}
def mwhere(d=0):
    out = []
    for _ in range(random.randint(0 if d else 1, 3)):
        if d < 2 and random.random() < 0.2: out.append(mwhere(d + 1)); continue
        op = random.choice(["exists", "missing", "past", "future", "past_within", "future_within", "eq", "ne", "lt", "le", "gt", "ge", "in", "contains", "starts_with"])
        x = {"path": random.choice(["record.a", "record.b", "record.c.a", "record.a.0", "record.b.-1", "record", "record.", "other.a"]), "op": op}
        if op in ("past_within", "future_within"): x["value"] = random.choice([0, 86400, 10 ** 7])
        elif op == "in": x["value"] = random.choice([[lit() for _ in range(random.randint(0, 4))], lit()])
        elif op not in ("exists", "missing", "past", "future"): x["value"] = lit()
        out.append(x)
    return {random.choice(["all", "any"]): out}
texts = ['{"a": 1e3}', '{"a": 1000.0, "b": 1.0}', '{"a": %d}' % NOW, None, "plain", '{"a": "\\u0000"}']
rnd = [(json.dumps(made()) if random.random() < 0.9 else random.choice(texts), json.dumps(mwhere())) for _ in range(4000)]
got = w.rows("SELECT o, t, c, public.core_when(json_build_object('record', CASE WHEN public.b2_json(t) IS NOT NULL THEN t::json END), c::jsonb, now()),"
             " public.core_when_rec(public.b2_json(t), t, c::jsonb, now()) FROM unnest(%s::text[], %s::text[]) WITH ORDINALITY u(t, c, o)", ([a for a, _ in rnd], [b for _, b in rnd]))
wrong = [g[1:] for g in got if g[3] is not g[4]]
C.add("3 core_when_rec answers what core_when answers over %d made-up records and wheres (%d true)" % (len(got), sum(1 for g in got if g[3])), not wrong and sum(1 for g in got if g[3]) > 400, wrong[:3])
CASES = [c for c in json.load(open(os.path.join(REPO, "shared", "contracts", "predicate.v1", "golden", "cases.json"), encoding="utf-8")) if "ctx" in c and set(c["ctx"]) == {"record"} and isinstance(c["ctx"]["record"], dict)]
wrong = [c for c in CASES if w.one("SELECT public.core_when_rec(%s::jsonb, %s, %s::jsonb, to_timestamp(%s))", (json.dumps(c["ctx"]["record"]),) * 2 + (json.dumps(c["when"]), c["clock"])) is not c["expect"]]
C.add("3 core_when_rec answers predicate.v1's golden cases (%d)" % len(CASES), not wrong and len(CASES) >= 10, wrong[:3])
C.add("4 core_app may not call core_when_rec", w.act(A, "SELECT public.core_when_rec('{}', '{}', '{}', now())").startswith("refused"))
finish("82_find_where", C, "core_find (filtered find speed) answers the step-59 body's rows, order and cursor places")
