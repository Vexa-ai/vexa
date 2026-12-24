"""core/tests/reading/find_sorted.py: the sorted find (core_find_sorted), built for speed, answers exactly what a plainer body of it
answers. That reference body is created here as core_find_sorted_ref (this test's database only) and both are read, page by page with
the cursor, as several callers over one set: values that are times (Z, offsets, fractions), ties, absent and JSON null values,
integer epochs written as 1000 and 1e3, text that is no time, records ended, records shared with an expired grant (candidates the
access check refuses), a where, held_by, both directions, lim 1..5000, kind NULL (every candidate) and records whose text starts with
{ but is no jsonb (the second, b2_json-checked pass), and the edges of the block-wise access check: most of the sorted
records hidden from the caller, ended and where-refused records at the front, paging across block ends, a caller who sees nothing. The tests 55_find and access/ended keep their own checks of the door's answers."""
import json, time
import psycopg
from lib import *

REF = """CREATE OR REPLACE FUNCTION public.core_find_sorted_ref(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters, the ended line among them; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))   -- C16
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
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         LIMIT most + 1) y
      ORDER BY y.seq LIMIT most + 1) x;
  END IF;
  IF coalesce(cardinality(cn), 0) > most THEN
    RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
  END IF;
  IF cn IS NULL THEN RETURN; END IF;
  -- the matches with their order key: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of the
  -- five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). One statement for both
  -- directions: up flips each key
  RETURN QUERY SELECT m.x, m.s, m.h, m.e, m.v FROM (
    SELECT c.x, c.s, o.h, o.e, o.v, o.e IS NOT NULL AS en, coalesce(o.e, 0) AS ec, coalesce(o.v, '') COLLATE "C" AS vc
      FROM unnest(cn, cs) c(x, s), public.core_access(cn) a, public.node n,
           LATERAL (SELECT CASE WHEN f IS NULL THEN true ELSE (public.b2_json(n.body) ->> f) IS NOT NULL END AS h,
                           CASE WHEN f IS NULL THEN extract(epoch FROM n.at) ELSE public.core_epoch(CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json -> f END) END AS e,
                           CASE WHEN f IS NOT NULL THEN public.b2_json(n.body) ->> f END AS v) o
     WHERE a.id = c.x AND n.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
       AND (cond IS NULL OR public.core_when(json_build_object('record', CASE WHEN public.b2_json(n.body) IS NOT NULL THEN n.body::json END), cond, now()))) m
   WHERE ah IS NULL
      OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
      OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
   ORDER BY CASE WHEN up THEN NOT m.h ELSE m.h END DESC, CASE WHEN up THEN NOT m.en ELSE m.en END DESC,
            CASE WHEN up THEN -m.ec ELSE m.ec END DESC, CASE WHEN up THEN NULL ELSE m.vc END DESC, CASE WHEN up THEN m.vc END,
            CASE WHEN up THEN -m.s ELSE m.s END DESC
   LIMIT lim;
END$$;

"""

su, app = fresh_db("core_find_sorted"); w = World("core_find_sorted", su, app); C = Checks()
su.execute("SET ROLE core_owner"); su.execute(REF); su.execute(
    "GRANT EXECUTE ON FUNCTION public.core_find_sorted_ref(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int) TO core_app")
su.execute("RESET ROLE")
A, B, X = (w.person(9901 + i, "person %d" % i) for i in range(3))
G = w.run(A, "SELECT core_node_new(%s)::text", (json.dumps({"kind": "Group", "name": "g"}),))[0][0]
w.link(A, G, G, SEE); w.join(A, B, G)

VALS = ["2026-11-01T10:00:00Z", "2026-11-01T10:00:00Z", "2026-11-01T12:00:00+02:00", "2026-11-01T10:00:00.5Z", "2026-11-03T09:00:00.123456Z",
        "2025-01-01T00:00:00-05:30", 1000, "1e3", 1762000000, 1762000000.5, "soon", "", "2026-13-01T00:00:00Z", "2026-11-01T10:00:60Z",
        None, "absent", True, {"at": 1}, [1], "2026-11-01T10:00:00z", "2026-11-01 10:00:00Z"]

def body(i, v):
    if v == "absent": return json.dumps({"kind": "Meeting", "title": "m%d" % i})
    if v == "1e3": return '{"kind": "Meeting", "title": "m%d", "started_at": 1e3}' % i          # as written: an epoch only as 1000
    return json.dumps({"kind": "Meeting", "title": "m%d" % i, "started_at": v, "n": i % 4})
mine = []
for i in range(120):
    v = VALS[i % len(VALS)]
    mine.append(w.run(A, "SELECT core_node_new(%s)::text", (body(i, v),))[0][0])
for n in mine[::9]: w.run(A, "SELECT core_end(%s, 'test')", (n,))                       # ended: only with ended
for n in mine[::5]: w.link(A, G, n, SEE)                                                 # held_by G
shared = [w.run(B, "SELECT core_node_new(%s)::text", (body(500 + i, VALS[(i * 7) % len(VALS)]),))[0][0] for i in range(30)]
for n in shared: w.link(B, A, n, SEE)
for n in shared[::3]: w.unlink(B, A, n, SEE); w.must(B, "INSERT INTO link (src, dst, kind, until) VALUES (%s, %s, 2, now() + interval '1 second')", (A, n))
bad = [w.run(A, "SELECT core_node_new(%s)::text", (t,))[0][0] for t in ('{"kind": "Meeting", "started_at": "2026-11-02T00:00:00Z", "z": "\\u0000"}', '{not json at all')]
# the edge set, kind Call: A sees 60 records; in front of them in the sort (newest and oldest) 400 of B's records whose grants to A
# have ended (candidates the access check refuses), 60 of A's records ended and 60 the where refuses (n = 2), so the first blocks
# hold nothing to answer and the answer comes from later blocks. Y sees nothing among 4,900 candidates (Z's grants to Y ended).
def call(i, at, n): return json.dumps({"kind": "Call", "title": "c%d" % i, "started_at": at, "n": n})
def ts(day, i): return "2026-%sT%02d:%02d:00Z" % (day, i // 60 % 24, i % 60)
vis = [w.run(A, "SELECT core_node_new(%s)::text", (call(i, ts("10-01", i), i % 3),))[0][0] for i in range(60)]
ended_front = [w.run(A, "SELECT core_node_new(%s)::text", (call(100 + i, ts("11-15", i), 1),))[0][0] for i in range(60)]
for n in ended_front: w.run(A, "SELECT core_end(%s, 'test')", (n,))
where_front = [w.run(A, "SELECT core_node_new(%s)::text", (call(200 + i, ts("11-20", i), 2),))[0][0] for i in range(60)]
hid = [r[0] for r in w.run(B, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b",
                           ([call(300 + i, ts("12-01", i) if i % 2 else "2020-01-01T00:%02d:%02dZ" % (i // 60, i % 60), 1) for i in range(400)],))]
w.must(B, "INSERT INTO link (src, dst, kind, until) SELECT %s, d, 2, now() + interval '2 seconds' FROM unnest(%s::uuid[]) d", (A, hid))
Y, Z = (w.person(9904 + i, "person %d" % (4 + i)) for i in range(2))
far = [r[0] for r in w.run(Z, "SELECT core_node_new(b)::text FROM unnest(%s::text[]) b",
                           ([call(1000 + i, ts("12-02", i), 1) for i in range(4900)],))]
w.must(Z, "INSERT INTO link (src, dst, kind, until) SELECT %s, d, 2, now() + interval '2 seconds' FROM unnest(%s::uuid[]) d", (Y, far))
W = w.person(9906, "person 6")                                                           # W sees 40 of 1,200 (spread): few visible
w.must(Z, "INSERT INTO link (src, dst, kind, until) SELECT %s, d, 2, CASE WHEN o %% 30 = 7 THEN NULL ELSE now() + interval '2 seconds' END "
          "FROM unnest(%s::uuid[]) WITH ORDINALITY u(d, o)", (W, far[:1200]))
time.sleep(2.5)                                                                          # a third of B's grants to A, and the edge set's grants, have ended

SQL = "SELECT id, seq, h, e, v FROM %s(%%s, NULL, %%s::jsonb, NULL, %%s, %%s, %%s, %%s, %%s, %%s::numeric, %%s, %%s, %%s, %%s, 5000)"
def pages(fn, who, kind, cond, held, hk, ended, f, up, lim, most=40):
    out, cur = [], (None, None, None, None)
    for _ in range(most):
        try: got = w.run(who, SQL % fn, (kind, cond, held, hk, ended, f) + cur + (up, lim))
        except psycopg.Error as e: out.append(e.sqlstate); break                        # past `most`: both must refuse alike
        out.append(got)
        if len(got) < lim: break
        r = got[-1]; cur = (r[2], r[3], r[4], r[1])
    return out

WHERE = json.dumps({"all": [{"path": "record.n", "op": "eq", "value": 1}]})
cases, diff, rows, seen_bad = 0, [], 0, False
for who in (A, B, X):
    for kind in ("Meeting", None):
        for f in ("started_at", "title", None, "nope"):
            for up in (False, True):
                for lim in (1, 7, 5000):
                    for ended in (False, True):
                        for cond, held, hk in ((None, None, None), (WHERE, None, None), (None, G, None), (None, G, 2)):
                            if (cond or held) and lim == 1: continue
                            if kind is None and (lim != 5000 or cond or held or f not in ("started_at", None)): continue   # every candidate of the fixture: once
                            a = pages("core_find_sorted", who, kind, cond, held, hk, ended, f, up, lim)
                            b = pages("core_find_sorted_ref", who, kind, cond, held, hk, ended, f, up, lim)
                            cases += 1; rows += sum(len(x) for x in a if isinstance(x, list))
                            if a != b: diff.append((who, kind, f, up, lim, ended, cond is not None, hk))
C.add("1 the fast body answers what the reference body answers, page by page, in %d queries (%d rows)" % (cases, rows), not diff and rows > 1000, diff[:3])
C.add("1 the set holds records whose text starts with { and is no jsonb (the b2_json-checked pass ran)",
      w.one("SELECT count(*) FROM node WHERE id = ANY (%s::uuid[]) AND left(body, 1) = '{' AND NOT pg_input_is_valid(body, 'jsonb')", (bad,)) == 2)
n_all = w.run(A, "SELECT count(*) FROM core_find_sorted(NULL, NULL, NULL, NULL, NULL, NULL, true, 'started_at', NULL, NULL, NULL, NULL, false, 5000, 5000)")[0][0]
C.add("2 past `most` both refuse with 54000",
      w.act(A, "SELECT * FROM core_find_sorted('Meeting', NULL, NULL, NULL, NULL, NULL, false, 'started_at', NULL, NULL, NULL, NULL, false, 5, 10)").startswith("refused: find: more than 10")
      and w.act(A, "SELECT * FROM core_find_sorted_ref('Meeting', NULL, NULL, NULL, NULL, NULL, false, 'started_at', NULL, NULL, NULL, NULL, false, 5, 10)").startswith("refused: find: more than 10"), n_all)

# the edge cases, each read page by page with the cursor from both bodies (lim 1..100 crosses the block ends 2*lim / 32, doubling)
edge, ediff, erows = 0, [], 0
for who in (A, W):
  for f in ("started_at", None):
    for up in (False, True):
        for lim in (1, 5, 20, 33, 100):
            for ended in (False, True):
                for cond in (None, WHERE):
                    a = pages("core_find_sorted", who, "Call", cond, None, None, ended, f, up, lim, most=80)
                    b = pages("core_find_sorted_ref", who, "Call", cond, None, None, ended, f, up, lim, most=80)
                    edge += 1; erows += sum(len(x) for x in a if isinstance(x, list))
                    if a != b: ediff.append((who == W, f, up, lim, ended, cond is not None))
C.add("3 kind Call, A behind 400 hidden, 60 ended and 60 where-refused records, W seeing 40 of 1,200: both bodies answer alike, page by page, in %d paged reads (%d rows)" % (edge, erows),
      not ediff and erows > 1000, ediff[:3])
first = lambda fn, lim, ended, cond, up=False: [str(r[0]) for r in w.run(A, SQL % fn, ("Call", cond, None, None, ended, "started_at", None, None, None, None, up, lim))]
p20, p20r = first("core_find_sorted", 20, False, None, True), first("core_find_sorted_ref", 20, False, None, True)
C.add("3 most sorted records are hidden (the 200 oldest in front): a full first page of 20 of A's visible records still comes back, as the reference body's",
      p20 == p20r and len(p20) == 20 and set(p20) <= set(vis), (len(p20), len(set(p20) - set(vis))))
pe, pw = first("core_find_sorted", 20, True, WHERE), first("core_find_sorted", 20, False, WHERE)
C.add("3 ended and where-refused records at the front: with ended and the where the first page is ended records, without ended only visible n = 1 ones, each as the reference body's",
      pe == first("core_find_sorted_ref", 20, True, WHERE) and len(pe) == 20 and set(pe) <= set(ended_front)
      and pw == first("core_find_sorted_ref", 20, False, WHERE) and len(pw) == 20 and set(pw) <= set(vis), (len(pe), len(pw)))
allp = pages("core_find_sorted", A, "Call", None, None, None, False, "started_at", False, 7, most=80)
C.add("3 the cursor walks A's 120 live Call records (60 behind 60 the where refuses) in 18 pages of 7 (the last short), each id once, as the reference body's",
      allp == pages("core_find_sorted_ref", A, "Call", None, None, None, False, "started_at", False, 7, most=80)
      and sorted(str(r[0]) for x in allp for r in x) == sorted(vis + where_front) and len(allp) == 18, len(allp))
def ms(fn):
    t = []
    for _ in range(7):
        t0 = time.perf_counter(); got = w.run(Y, SQL % fn, ("Call", None, None, None, False, "started_at", None, None, None, None, False, 50)); t.append((time.perf_counter() - t0) * 1000)
        assert got == [], got
    return sorted(t)[3]
ms_new, ms_ref = ms("core_find_sorted"), ms("core_find_sorted_ref")
C.add("3 a caller who sees nothing among %d candidates gets an empty page: %.1f ms (reference body %.1f ms), median of 7" % (len(far), ms_new, ms_ref),
      ms_new < 1.5 * ms_ref + 5, (ms_new, ms_ref))
print("edge: %d paged reads, %d rows; Y empty page at %d candidates: new %.1f ms, reference %.1f ms" % (edge, erows, len(far), ms_new, ms_ref))
finish("find_sorted", C, "core_find_sorted (sorted find speed) answers the reference body's rows, order, ties and cursor places")
