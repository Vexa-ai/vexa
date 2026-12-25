-- What         lists stay fast beside a long record that waits for its words, and a package takes back its own collection
--              A find reads the kind of a waiting record from its head and looks for a word in its text as it stands, where it split the whole
--              text into words before, for every waiting record and every find
-- Rows         none is written, changed or deleted by the step; two functions are added, three replaced
-- Access       nobody sees more: a find gives the same records in the same order. WIDER for a release only, which is the operator's: it may take
--              as its package's own a Collection in no Setup that the operator alone wrote, when its key names the folder of the package's Setup
--              in force and that Setup has no list of its records. Never a Group. Taking it moves no right on it or on what is filed in it; from
--              then on the package's releases may rewrite its body and end it, as any record of the package
-- Way back     a new step with core_find_queued, core_find_sorted and core_apply_adoptable of step 123; the two new functions are then called by
--              nothing. A collection taken in meanwhile stays the package's, by the list in its Setup
-- from_sql: a26ab90ecd9980e8
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_kind_is(x uuid, k text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(k) NOT BETWEEN 1 AND 94 OR public.core_kind_of(x) IS DISTINCT FROM k THEN false
              WHEN k ~ '^[-0-9{[]' OR k IN ('true', 'false') THEN
                coalesce((SELECT jsonb_typeof(public.b2_json(n.body) -> 'kind') = 'string' FROM public.node n WHERE n.id = x), false)
              ELSE true END
$$;

CREATE OR REPLACE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
  SELECT n.seq, n.id FROM public.node n
   WHERE n.id IN (SELECT p.node FROM public.search_pending p WHERE p.key = ANY (ks))
     AND CASE WHEN EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 6) = '#kind:' AND NOT public.core_kind_is(n.id, substr(w.t, 7))) THEN false
              WHEN NOT EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') THEN true
              ELSE (SELECT bool_and(CASE WHEN strpos(y.b, w.t) = 0 THEN false ELSE y.b ~ ('(^|[^[:alnum:]_])' || w.t || '($|[^[:alnum:]_])') END)
                      FROM (SELECT lower(n.body) AS b OFFSET 0) y, unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') END
$$;

CREATE OR REPLACE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[];
        sx uuid[]; ss bigint[]; sh boolean[]; se numeric[]; sv text[]; cnt int; p int := 1; blk int; got int := 0; hit int[]; ord int[]; ox uuid[]; stp int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        walks boolean; turn int; judged bigint := 0; passed bigint := 0;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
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
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  walks := words IS NULL AND kind IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
           AND CASE WHEN f IS NULL THEN public.core_heads_filled() AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
                    ELSE (ah IS NULL OR aseq IS NOT NULL) AND f = ANY (public.core_order_fields(kind))
                         AND EXISTS (SELECT 1 FROM public.sort_kind d WHERE d.kind = core_find_sorted.kind AND d.done) END;
  -- 1 a short walk (20 x lim records), 2 the sort, 3 the long walk, when there is too much to sort. Each goes on where the one before ended.
  -- The short walk is left out for a caller who reaches no more than 500 records of the kind, and for a condition with a range of its own.
  turn := CASE WHEN walks AND ofld IS NULL AND (SELECT count(*) FROM (SELECT 1 FROM unnest(ks) kk(id) JOIN public.search_idx s ON s.key = kk.id
                                                                       WHERE s.term = t1 LIMIT 501) few) > 500 THEN 1 ELSE 2 END;
  LOOP
    WHILE turn <> 2 AND (turn = 3 OR passed < 20 * lim) LOOP
      IF judged >= most OR passed >= 20::bigint * most THEN
        RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
      END IF;
      blk := least(greatest(2 * lim, 32) * (1 + passed / 1000), 5000);
      SELECT array_agg(w.x ORDER BY w.i), array_agg(w.s ORDER BY w.i), array_agg(w.h ORDER BY w.i), array_agg(w.e ORDER BY w.i), array_agg(w.v ORDER BY w.i)
        INTO sx, ss, sh, se, sv FROM public.core_find_walk(kind, f, ah, ae, av, aseq, up, blk) WITH ORDINALITY w(x, s, h, e, v, i);
      cnt := coalesce(cardinality(sx), 0); passed := passed + cnt;
      EXIT WHEN cnt = 0;
      ah := sh[cnt]; ae := se[cnt]; av := sv[cnt]; aseq := ss[cnt];
      -- the caller's candidates, as the sort has them: with an entry of the kind's term under one of their keys, or queued under one
      ord := ARRAY(SELECT c.i FROM unnest(sx) WITH ORDINALITY c(x, i)
                    WHERE EXISTS (SELECT 1 FROM unnest(ks) kq(id) JOIN public.search_idx s ON s.key = kq.id AND s.term = t1 AND s.node = c.x WHERE s.seq IS NOT NULL)
                       OR EXISTS (SELECT 1 FROM public.search_pending sp
                                   WHERE sp.node = c.x AND sp.key = ANY (ks) AND public.core_kind_is(sp.node, core_find_sorted.kind)) ORDER BY c.i);
      IF cardinality(ord) > 0 THEN
        judged := judged + cardinality(ord);
        hit := public.core_find_judge(ARRAY(SELECT c.x FROM unnest(sx) WITH ORDINALITY c(x, i) WHERE c.i = ANY (ord) ORDER BY c.i),
                                      cond, inside, held, hk, ended, fk, res, lim - got);
        RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v FROM unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                      WHERE u.k = ANY (ARRAY(SELECT ord[j] FROM unnest(hit) j)) ORDER BY u.k;
        got := got + cardinality(hit);
      END IF;
      EXIT WHEN got >= lim OR cnt < blk;
    END LOOP;
    IF got >= lim OR (turn <> 2 AND cnt < blk) THEN RETURN; END IF;    -- enough, or the end of the order
    turn := 2; ord := NULL;
    -- the candidates: per key every entry of the set, one per node (DISTINCT ON seq), at most most + 1 read; past most, refused
    IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its range of the index is the candidates
      SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
        FROM public.core_order_cands(kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
    ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the word index is being filled: the same candidates, read slower
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g LIMIT most + 1) y0
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
          ) y
        ORDER BY y.seq LIMIT most + 1) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT s.seq, s.node FROM public.search_idx s
           WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL
             AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                   SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
           LIMIT most + 1) y0
            UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q ORDER BY q.seq LIMIT most + 1)   -- and what is still queued
          ) y
        ORDER BY y.seq LIMIT most + 1) x;
    END IF;
    IF coalesce(cardinality(cn), 0) > most THEN
      IF turn = 2 AND walks THEN turn := 3; CONTINUE; END IF;
      RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
    END IF;
    IF cn IS NULL THEN RETURN; END IF;
    EXIT;
  END LOOP;
  -- few of the set visible to the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first and only what the
  -- caller may see is read on; else it runs block by block below. The answer is the same: core_access judges each id on its own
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
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ox has the ids in that order. Then the filters on a block at a time, twice the size each time,
  -- until lim match or none is left. No statement reads the candidate arrays by position per entry (each such read costs a copy of
  -- the array); they are matched by position instead.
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
    hit := ARRAY(SELECT j + p - 1 FROM unnest(public.core_find_judge(ox[p:p + blk - 1], cond, inside, held, hk, ended, fk, res, lim - got)) j);
    IF cardinality(hit) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hit) WITH ORDINALITY j(n, o), unnest(ord) WITH ORDINALITY q(k, n),
                          unnest(sx, ss, sh, se, sv) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hit); p := p + blk; blk := blk * 2;
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION core_apply_folder(x uuid, word text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN length(m.key) <= 200 AND m.key ~ '^[a-z]+:[^/:]+/[^/]+$' AND split_part(m.key, ':', 1) = word
              THEN CASE WHEN public.core_key_id_of(public.core_operator(), m.key) = x THEN split_part(split_part(m.key, ':', 2), '/', 1) END END
    FROM (SELECT f.body->>'key' AS key FROM public.fact f WHERE f.node = x AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) m
$$;

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of(public.core_operator(), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = public.core_operator()
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF k = 'Collection' THEN
    SELECT ld.setup INTO s FROM public.landed ld JOIN public.node m ON m.id = ld.setup
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr AND NOT public.b2_json(m.body) ? 'owns'
       AND public.core_apply_op_written(ld.setup) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)
       AND public.core_apply_folder(ld.setup, 'setup') = public.core_apply_folder(x, 'collection');
  END IF;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'key', 'setup', s) END;
END$$;
