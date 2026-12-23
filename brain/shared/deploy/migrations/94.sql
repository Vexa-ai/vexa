-- deploy/migrations/94.sql . step 93 -> 94 (core/sql/55-end.sql, 69-find-facts.sql, 17 Dec 2026), **NODATA**: speed only.
-- A find ordered by last write (core_find_sorted with f NULL: pkg's "since" reads, newest written first, read until past a time)
-- read the kind's whole candidate set, worked out every candidate's order key and sorted them all to answer the first lim: its
-- cost grew with the kind, not with lim (pkg on the stand, 17 Dec: 18 calls, 10.1 s). Now, for such a find with no words and
-- no field range, past no cursor or a last-write one, the nodes are walked in the sort's own order (node_at: at, then seq, either
-- direction, from the cursor), at most 20 x lim of them; a block at a time (2 x lim, doubling), those with an entry of the kind's
-- term under a key the caller reads by (the same ks, t1 and more, each under its own key, one per node) pass the same filters
-- (core_access, inside, held, ended, the where) until lim match. Answered when lim match or the walk reached the last node; else the
-- whole set is sorted as before. Nothing names a kind. A node's entries carry its seq (47-find.sql), so the order is the sort's.
-- Same answers (bench host, rolled back, old against new: three kinds of 40000, 20000 and 5000 records; up and down; the first lim and the
-- next from its cursor; lim 200 and 5; every record at one time, and one kind spread over 500 minutes, ~80 to a minute, older and
-- newer than the rest): 2460 answers each, 0 differ. The first 200 of the 40000, the newest written: 179 ms to 14 ms; when the walk
-- gives up: 179 to 198 ms. One answer differs on purpose: past `most` candidates the sort refuses (54000); a walk that answers does
-- not count them.
-- 1. index node_at ON node (at, seq): general, no predicate. Built inside this step's transaction: it locks node in SHARE mode while
--    it builds, so every node write waits for the build (131k nodes, 45 ms). Rolled in a quiet window.
--    Write cost (bench host, session_replication_role replica, rolled back): 2000 node edits 615.6 ms without it, 595.7 ms with it; 2000 inserts 20.2 ms and
--    17.8 ms: within noise. Step 91's probes time link only, so node writes were timed directly.
-- 2. core_find_sorted: same signature, settings and grants (CREATE OR REPLACE keeps owner and grants); the walk above added.
-- One index added; no table, column or constraint touched; nothing stored is written or deleted. Code of step 56 on runs on it unchanged.
-- Undo: CREATE OR REPLACE core_find_sorted as step 93 had it, then DROP INDEX node_at.
-- from_sql: 9caaf2a28215768d
-- compat_min: 56
SET ROLE core_owner;

CREATE INDEX node_at ON public.node (at, seq);

CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
-- body: core_find's keys and candidates with no scan bound and no cursor (the set is read whole, at most most + 1 entries, else
-- RAISE ... USING ERRCODE = '54000'); core_find's filters, the ended line among them; for each match h = value present, e = core_epoch(value), v = value text
-- (f NULL: h true, e = extract(epoch FROM node.at), v NULL); the matches past (ah, ae, av, aseq) in the order
-- h DESC, e DESC NULLS LAST, v COLLATE "C" DESC, seq DESC (each flipped when up), the first lim.
-- Step 59 (sorted find speed): the same answers, in two passes. (1) Every candidate's order key from ONE parse of its record (two
-- only when a record of the set starts with { and is no jsonb). (2) From the front of the order (a bounded sort of the keys), the
-- filters (core_access, inside, held, ended, cond) on a block at a time (2 x lim, at least 32, doubling) until lim match: each
-- filter judges one candidate on its own, so the first lim that pass are the ones the one-statement body answered. Before: every
-- candidate was judged and its record parsed ~5 times.
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- step 63: the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;   -- step 64
        wx uuid[]; we numeric[]; wn int; wcap int; ce numeric[];   -- step 94: the walk by last write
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
  -- step 94: ordered by last write (f NULL), of a kind, with no words and no field range, past no cursor or a last-write one: the
  -- nodes walked in that order (node_at: at, then seq, the sort's own key), at most 20 x lim of them past the cursor; those with an
  -- entry of the kind's term under a key the caller reads by (the same ks, t1 and more, each judged under its own key, one per node)
  -- are the candidates in the sort's order; then the same filters, the first lim. Answered when lim match or the walk reached the
  -- end of the nodes; else the whole set is sorted as before. A node's entries carry its seq (47-find.sql), so the order is the same.
  IF f IS NULL AND words IS NULL AND kind IS NOT NULL AND ofld IS NULL
     AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
     AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done) THEN
    wcap := 20 * lim;
    IF up THEN
      SELECT array_agg(w.id ORDER BY w.at, w.seq), array_agg(extract(epoch FROM w.at) ORDER BY w.at, w.seq), count(*) INTO wx, we, wn FROM (
        SELECT n.id, n.seq, n.at FROM public.node n
         WHERE ae IS NULL OR (n.at >= to_timestamp(ae::float8) - interval '1 millisecond' AND (extract(epoch FROM n.at), n.seq) > (ae, aseq))
         ORDER BY n.at, n.seq LIMIT wcap + 1) w;
    ELSE
      SELECT array_agg(w.id ORDER BY w.at DESC, w.seq DESC), array_agg(extract(epoch FROM w.at) ORDER BY w.at DESC, w.seq DESC), count(*)
        INTO wx, we, wn FROM (
        SELECT n.id, n.seq, n.at FROM public.node n
         WHERE ae IS NULL OR (n.at <= to_timestamp(ae::float8) + interval '1 millisecond' AND (extract(epoch FROM n.at), n.seq) < (ae, aseq))
         ORDER BY n.at DESC, n.seq DESC LIMIT wcap + 1) w;
    END IF;
    -- a block of the walked nodes at a time (2 x lim, at least 32, doubling): their entries, then the filters, until lim match
    IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
    blk := greatest(2 * lim, 32); sx := '{}'; ss := '{}'; se := '{}';
    WHILE p <= coalesce(wn, 0) AND cardinality(sx) < lim LOOP
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.q ORDER BY c.i), array_agg(c.e ORDER BY c.i) INTO cn, cs, ce FROM (
        SELECT c.x, c.e, c.i, (SELECT s.seq FROM public.search_idx s
                                 WHERE s.node = c.x AND s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL
                                   AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                                         SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
                                 LIMIT 1) AS q
          FROM unnest(wx[p:p + blk - 1], we[p:p + blk - 1]) WITH ORDINALITY c(x, e, i)) c
       WHERE c.q IS NOT NULL;
      IF cn IS NOT NULL THEN
        hit := ARRAY(
          SELECT c.i FROM unnest(cn) WITH ORDINALITY c(x, i), public.core_access(cn) a, public.node nd
           WHERE a.id = c.x AND nd.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR public.core_ended_at(c.x) IS NULL)
             AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
           ORDER BY c.i LIMIT lim - cardinality(sx));
        sx := sx || ARRAY(SELECT cn[j] FROM unnest(hit) j); ss := ss || ARRAY(SELECT cs[j] FROM unnest(hit) j);
        se := se || ARRAY(SELECT ce[j] FROM unnest(hit) j);
      END IF;
      p := p + blk; blk := 2 * blk;
    END LOOP;
    IF cardinality(sx) >= lim OR coalesce(wn, 0) <= wcap THEN
      RETURN QUERY SELECT u.x, u.s, true, u.e, NULL::text FROM unnest(sx, ss, se) WITH ORDINALITY u(x, s, e, o) ORDER BY u.o;
      RETURN;
    END IF;
    cn := NULL; cs := NULL; hit := NULL; res := NULL; sx := NULL; ss := NULL; se := NULL; p := 1;
  END IF;
  -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
  IF ofld IS NOT NULL THEN   -- step 64: the where bounds a field the kind's Type lists: its index range is the candidates (70-order-index.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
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
  -- (0) few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first, as
  -- the step-54 body's did, and only what the caller may see is read on; else (2) judges block by block. The answer is the same
  -- either way, core_access judges each id on its own.
  IF cardinality(cn) > 256 THEN
    stp := cardinality(cn) / 64;
    IF (SELECT count(*) FROM public.core_access(ARRAY(SELECT c.x FROM unnest(cn) WITH ORDINALITY c(x, i) WHERE c.i % stp = 0))) < 16 THEN
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.s ORDER BY c.i) INTO cn, cs
        FROM unnest(cn, cs) WITH ORDINALITY c(x, s, i), public.core_access(cn) a WHERE a.id = c.x;
      IF cn IS NULL THEN RETURN; END IF;
    END IF;
  END IF;
  -- (1) the order key of every candidate: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of
  -- the five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). j is the value at f,
  -- read from ONE parse of the record: h = j ->> is not NULL; v = j's text as ->> gives it (jt); e = core_epoch of the value as the
  -- json text has it. A string is the same string either way, so its epoch is core_epoch's own check and conversion written out
  -- here (a SQL function that calls a STABLE one is not inlined, and a call costs more than the check; keep the two the same):
  -- core_epoch's pattern is matched by mapping every digit to 9 and comparing with its 21 forms (7 fractions x Z, +hh:mm, -hh:mm),
  -- the same strings at a fraction of a regex's cost. A number is read from the json text with core_epoch itself (jsonb would write
  -- 1e3 as 1000); anything else has no epoch. The record is read as b2_json reads it: text whose first character after spaces is {
  -- and that is jsonb. The first try casts it straight (one parse); if any record of the set passes the { check and is no jsonb, the
  -- cast fails and the statement runs again with b2_json itself on each record, so the keys are b2_json's either way. The { check
  -- reads the first 64 characters only (the whole text only when those are all spaces). Each level is OFFSET 0: every value worked
  -- out once, and only for the candidates. The keys are kept as they come; (2) orders them
  LOOP
    BEGIN
      SELECT array_agg(m.x), array_agg(m.s), array_agg(m.h), array_agg(m.e), array_agg(m.v)   -- one aggregate: the same order in each
        INTO sx, ss, sh, se, sv FROM (
          SELECT k.x, k.s, k.h, k.e, k.v, k.e IS NOT NULL AS en, coalesce(k.e, 0) AS ec, coalesce(k.v, '') COLLATE "C" AS vc FROM (
            SELECT b.x, b.s, CASE WHEN f IS NULL THEN true ELSE b.jt IS NOT NULL END AS h,
                   CASE WHEN f IS NULL THEN extract(epoch FROM b.at)
                        WHEN b.jk = 'string'
                         AND translate(b.jt, '0123456789', '9999999999') IN (
                               '9999-99-99T99:99:99Z', '9999-99-99T99:99:99.9Z', '9999-99-99T99:99:99.99Z', '9999-99-99T99:99:99.999Z',
                               '9999-99-99T99:99:99.9999Z', '9999-99-99T99:99:99.99999Z', '9999-99-99T99:99:99.999999Z',
                               '9999-99-99T99:99:99+99:99', '9999-99-99T99:99:99.9+99:99', '9999-99-99T99:99:99.99+99:99',
                               '9999-99-99T99:99:99.999+99:99', '9999-99-99T99:99:99.9999+99:99', '9999-99-99T99:99:99.99999+99:99',
                               '9999-99-99T99:99:99.999999+99:99',
                               '9999-99-99T99:99:99-99:99', '9999-99-99T99:99:99.9-99:99', '9999-99-99T99:99:99.99-99:99',
                               '9999-99-99T99:99:99.999-99:99', '9999-99-99T99:99:99.9999-99:99', '9999-99-99T99:99:99.99999-99:99',
                               '9999-99-99T99:99:99.999999-99:99')
                         AND substr(b.jt, 18, 2) <> '60' AND pg_input_is_valid(b.jt, 'timestamptz')
                          THEN extract(epoch FROM b.jt::timestamptz)
                        WHEN b.jk = 'number' THEN public.core_epoch(b.body::json -> f) END AS e,
                   b.jt AS v
              FROM (SELECT j.x, j.s, j.at, j.body, j.j #>> '{}' AS jt, jsonb_typeof(j.j) AS jk FROM (
                      SELECT t.x, t.s, t.at, t.body,
                             CASE WHEN f IS NULL THEN NULL
                                  WHEN slow THEN public.b2_json(t.body) -> f
                                  WHEN left(ltrim(substr(t.body, 1, 64)), 1) = '{'
                                    OR (ltrim(substr(t.body, 1, 64)) = '' AND left(ltrim(t.body), 1) = '{') THEN t.body::jsonb -> f END AS j
                        FROM (SELECT c.x, c.s, n.at, n.body FROM unnest(cn, cs) c(x, s), public.node n WHERE n.id = c.x AND n.id = ANY (cn) OFFSET 0) t
                      OFFSET 0) j
                    OFFSET 0) b
            OFFSET 0) k) m
         WHERE ah IS NULL
            OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
            OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq));
      EXIT;
    EXCEPTION WHEN OTHERS THEN
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
  cnt := coalesce(cardinality(sx), 0);
  blk := greatest(2 * lim, 32);
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on the block p .. p + blk - 1 of them,
  -- until lim match or none is left; the matches come out in order. No statement reads the candidate arrays by position per entry
  -- (each such read costs a copy of the array); they are matched by position instead.
  WHILE p <= cnt AND got < lim LOOP
    IF ord IS NULL OR cardinality(ord) < least(p + blk - 1, cnt) THEN
      ord := ARRAY(
        SELECT u.i FROM unnest(sh, se, sv, ss) WITH ORDINALITY u(h, e, v, s, i)
         ORDER BY CASE WHEN up THEN NOT u.h ELSE u.h END DESC, CASE WHEN up THEN u.e IS NULL ELSE u.e IS NOT NULL END DESC,
                  CASE WHEN up THEN -coalesce(u.e, 0) ELSE coalesce(u.e, 0) END DESC,
                  CASE WHEN up THEN NULL ELSE coalesce(u.v, '') COLLATE "C" END DESC, CASE WHEN up THEN coalesce(u.v, '') COLLATE "C" END,
                  CASE WHEN up THEN -u.s ELSE u.s END DESC
         LIMIT CASE WHEN ord IS NULL THEN blk ELSE cnt END);
      ox := ARRAY(SELECT s.x FROM unnest(ord) WITH ORDINALITY o(k, n), unnest(sx) WITH ORDINALITY s(x, k) WHERE s.k = o.k ORDER BY o.n);
    END IF;
    hit := ARRAY(
      SELECT c.i + p - 1
        FROM unnest(ox[p:p + blk - 1]) WITH ORDINALITY c(x, i), public.core_access(ox[p:p + blk - 1]) a, public.node nd
       WHERE a.id = c.x AND nd.id = c.x
         AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
         AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                        AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
         AND (ended OR public.core_ended_at(c.x) IS NULL)          -- an ended node only with ended=1
         AND (cond IS NULL OR public.core_when_rec(public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res), nd.body, cond, now()))
       ORDER BY c.i LIMIT lim - got);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;
