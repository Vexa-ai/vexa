-- What         the clock reads less at rest, a condition costs what it asks, and who may see a record is read from one index,
--              and a look at a release reads who may see a record only for the few that an earlier release marked
-- Rows         none is written, changed or deleted by the step; six functions are replaced and one index is made on the see and change links
-- Access       nobody gains or loses a right, and nobody sees more or less: a right ends at its own time as before, and the clock writes
--              the same records of it. The index holds what the table says, the end time too
-- Way back     a new step with the six functions of step 127, and the index dropped; nothing written meanwhile depends on them
-- from_sql: 4dfb4ba6dc977014
-- compat_min: 56
-- locks_shared: link_grant
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_lapse_due(lim int) RETURNS TABLE (lapsed int, next_due timestamptz) LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; n int := 0; k uuid; w_until timestamptz; w_tx xid8 := pg_snapshot_xmin(pg_current_snapshot());   -- w_tx: the stream position this call reads up to
        more boolean;
        m_until timestamptz; m_tx xid8;                  -- the last mark on k; none yet: every past end is read
        m_age int;                                       -- how many transactions ago m_tx was; null: not to be told from a row's own number
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the clock is run by the worker only' USING ERRCODE = '42501'; END IF;
  k := public.core_key_id('core:lapse');                 -- the caller is the worker (checked above): the same id on every brain
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = k) THEN
    PERFORM public.core_node_key('core:lapse', '{"kind":"Clock"}');   -- first call on a fresh, migrated or BOOTSTRAP_FIXTURE=1 brain
  END IF;
  PERFORM 1 FROM public.node WHERE id = k FOR UPDATE SKIP LOCKED;     -- one clock writes a window
  IF NOT FOUND THEN lapsed := 0; next_due := NULL; RETURN NEXT; RETURN; END IF;   -- another clock has it: nothing written
  SELECT (f.body->>'until')::timestamptz, (f.body->>'tx')::xid8 INTO m_until, m_tx
    FROM public.fact f WHERE f.node = k AND f.source = 'clock' AND f.body->>'op' = 'lapse.mark' ORDER BY f.id DESC LIMIT 1;
  w_until := m_until;
  -- a grant's record is written with its row, so a row older than the mark has no record since: its target's facts need not be read. A
  -- row's number is only 32 bits long, and a restored database starts its numbers again: then every row is asked
  m_age := CASE WHEN pg_snapshot_xmax(pg_current_snapshot())::text::bigint - m_tx::text::bigint BETWEEN 0 AND 2000000000 THEN age(m_tx::xid) END;
  -- an end at or past the mark's until, or a grant record written in the stream at or after the mark's tx (committed
  -- late, its end already below the mark); never a grant that already has its lapsed record (this clock's, or link_rec's for an
  -- end already past when it was written), so each lapse is written once
  FOR r IN SELECT l.src, l.kind, l.dst, l.until FROM public.link_grant l
            WHERE l.until IS NOT NULL AND l.until <= now()
              AND (m_until IS NULL OR l.until >= m_until
                   OR (m_age IS NULL OR age(l.xmin) <= m_age)
                      AND EXISTS (SELECT 1 FROM public.fact g WHERE g.node = l.dst AND g.tx >= m_tx
                                AND g.body->>'side' = 'dst' AND g.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN g.source = 'core' THEN (g.body->>'until')::timestamptz = l.until END))
              AND NOT EXISTS (SELECT 1 FROM public.fact x WHERE x.node = l.dst
                                AND x.body->>'side' = 'dst' AND x.body->'lapsed' = 'true'::jsonb AND x.body->'kind' = to_jsonb(l.kind)
                                AND CASE WHEN x.source = 'core' THEN (x.body->>'until')::timestamptz = l.until END
                                AND (l.src = '00000000-0000-0000-0000-000000000001'::uuid OR EXISTS (SELECT 1 FROM public.fact y
                                       WHERE y.node = l.src AND y.source = 'core' AND y.body->>'side' = 'src' AND y.body->'lid' = x.body->'lid')))
            ORDER BY l.until LIMIT least(greatest(coalesce(lim, 500), 1), 5000) LOOP
    PERFORM public.core_lapse_rec(r.src, r.dst, r.kind, r.until); n := n + 1;
    IF r.kind = 3 THEN INSERT INTO public.lapse_sweep (src, dst) VALUES (r.src, r.dst) ON CONFLICT (src, dst) DO UPDATE SET at = now(), node = NULL, writer = NULL; END IF;
    w_until := greatest(w_until, r.until);                -- the latest end time covered so far
  END LOOP;
  IF n > 0 THEN                                          -- the watermark goes with the lapse halves, in this one transaction
    INSERT INTO public.fact (node, body, source)         -- on core:lapse (k); source clock, not core: fact_source_guard keeps core for core_rec
      VALUES (k, jsonb_build_object('op', 'lapse.mark', 'until', w_until, 'tx', w_tx::text), 'clock');
  END IF;
  more := public.core_lapse_sweep(200, n = 0);
  lapsed := n; next_due := CASE WHEN more THEN now() ELSE (SELECT min(l.until) FROM public.link_grant l WHERE l.until > now()) END; RETURN NEXT;
END$$;

CREATE OR REPLACE FUNCTION core_cmp(o text, a jsonb, b jsonb) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
BEGIN
  IF o = 'eq' THEN RETURN jsonb_typeof(a) = jsonb_typeof(b) AND a = b;
  ELSIF o = 'ne' THEN RETURN NOT (jsonb_typeof(a) = jsonb_typeof(b) AND a = b);
  ELSIF o IN ('lt', 'le', 'gt', 'ge') THEN
    RETURN jsonb_typeof(a) = jsonb_typeof(b) AND CASE jsonb_typeof(a)
         WHEN 'number' THEN CASE o WHEN 'lt' THEN a::numeric < b::numeric WHEN 'le' THEN a::numeric <= b::numeric
                                   WHEN 'gt' THEN a::numeric > b::numeric ELSE a::numeric >= b::numeric END
         WHEN 'string' THEN CASE o WHEN 'lt' THEN (a #>> '{}') COLLATE "C" < (b #>> '{}') WHEN 'le' THEN (a #>> '{}') COLLATE "C" <= (b #>> '{}')
                                   WHEN 'gt' THEN (a #>> '{}') COLLATE "C" > (b #>> '{}') ELSE (a #>> '{}') COLLATE "C" >= (b #>> '{}') END
         ELSE false END;
  ELSIF o = 'in' THEN
    RETURN jsonb_typeof(b) = 'array' AND EXISTS (SELECT 1 FROM jsonb_array_elements(b) y WHERE jsonb_typeof(y) = jsonb_typeof(a) AND y = a);
  ELSIF o = 'contains' AND jsonb_typeof(a) = 'array' THEN
    RETURN EXISTS (SELECT 1 FROM jsonb_array_elements(a) y WHERE jsonb_typeof(y) = jsonb_typeof(b) AND y = b);
  ELSIF o = 'contains' AND jsonb_typeof(a) = 'string' THEN RETURN jsonb_typeof(b) = 'string' AND strpos(a #>> '{}', b #>> '{}') > 0;
  ELSIF o = 'starts_with' THEN
    RETURN jsonb_typeof(a) = 'string' AND jsonb_typeof(b) = 'string' AND starts_with(a #>> '{}', b #>> '{}');
  END IF;
  RETURN false;
END$$;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        fx text := public.core_where_needs_fact(cond);   -- a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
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
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its index range is the candidates (reading/index-fields.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (else,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res)
                 WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  IF tm THEN PERFORM public.core_timing_add('core_find.filter', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_find_judge(ids uuid[], cond jsonb, inside uuid, held uuid, hk smallint, ended boolean, fk text[], res text[], lim int)
RETURNS int[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  RETURN ARRAY(
    SELECT c.i FROM unnest(ids) WITH ORDINALITY c(x, i), public.core_access(ids) a, public.node nd
     WHERE a.id = c.x AND nd.id = c.x
       AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
       AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                      AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
       AND (ended OR public.core_ended_at(c.x) IS NULL)
       AND (cond IS NULL OR public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(public.b2_json(nd.body), c.x, fk, a.chg, res)
                                                     ELSE public.b2_json(nd.body) END, nd.body, cond, now()))
     ORDER BY c.i LIMIT lim);
END$$;

CREATE OR REPLACE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int,
                           ofp text[] DEFAULT NULL, agg text DEFAULT NULL, byp text[] DEFAULT NULL, most_groups int DEFAULT NULL,
                           most_cells int DEFAULT NULL, byp2 text[] DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; sqs bigint[] := '{}'; got uuid[]; gots bigint[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint;
        judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb; ncell bigint;
        vz jsonb := CASE agg WHEN 'count' THEN '0'::jsonb WHEN 'sum' THEN '"0"'::jsonb ELSE 'null'::jsonb END;   -- v of no node
        z0 jsonb; zv jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784))
     OR (ofp IS NULL) <> (agg IS NULL)
     OR (agg IS NOT NULL AND (agg NOT IN ('count', 'sum', 'least', 'most', 'latest') OR coalesce(cardinality(ofp), 0) NOT BETWEEN 1 AND 6))
     OR (byp IS NOT NULL AND (coalesce(cardinality(byp), 0) NOT BETWEEN 1 AND 6 OR coalesce(most_groups, 0) < 1 OR coalesce(most_cells, 0) < 1))
     OR (byp2 IS NOT NULL AND (byp IS NULL OR coalesce(cardinality(byp2), 0) NOT BETWEEN 1 AND 6))
     THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial).
  -- Each node's seq with it (find's own order: latest with no tp)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), coalesce(array_agg(f.seq) FILTER (WHERE f.id IS NOT NULL), '{}'),
           count(f.id)::int, (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, gots, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; sqs := sqs || gots; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  -- the whole count: core_find judged each of them, its rights too, in this same statement, so nothing is read a second time
  IF u IS NULL AND np = 0 AND ofp IS NULL AND byp IS NULL THEN
    RETURN (SELECT jsonb_build_object('buckets', jsonb_build_array(jsonb_build_object('at', NULL, 'n', q.n, 'split', '[]'::jsonb)), 'scanned', q.n, 'partial', cut)
              FROM (SELECT count(DISTINCT z.zi) AS n FROM unnest(ids) z(zi)) q);
  END IF;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  z0 := (SELECT coalesce(jsonb_agg(0), '[]'::jsonb) FROM generate_series(1, np));
  zv := (SELECT coalesce(jsonb_agg(vz), '[]'::jsonb) FROM generate_series(1, np));
  -- the count, grouped here: each node once, its time, each of sp, its group and value. core_find answers only what the caller may see, in
  -- this same statement; core_access is asked again only when sp reads facts, for those that only who may change the record reads (chg).
  -- A bucket's key is its time, or 'infinity' for the one bucket with no tp (answered at null), so every match below is an equality
  WITH q AS (SELECT z.zi, max(z.zs) AS sq FROM unnest(ids, sqs) z(zi, zs) GROUP BY z.zi),
  r AS (
    SELECT v.id, v.body, a.chg, q.sq,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM q JOIN public.node v ON v.id = q.zi
           LEFT JOIN (SELECT c.id, c.chg FROM public.core_access(ARRAY(SELECT q.zi FROM q)) c WHERE cardinality(fk) > 0) a ON a.id = q.zi),
  b AS (
    SELECT r.id, r.sq, r.e,
           CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') ELSE 'infinity'::timestamp END AS at,
           ARRAY(SELECT public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(r.j, r.id, fk, r.chg, res) ELSE r.j END, r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h,
           CASE WHEN byp IS NOT NULL THEN r.j #>> byp END AS gv, CASE WHEN byp2 IS NOT NULL THEN r.j #>> byp2 END AS gv2,
           CASE WHEN ofp IS NOT NULL THEN r.j #> ofp END AS x
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  -- each node's group size first (a window over b itself), then the groups ranked on it: greatest n first, ties by value, null last
  bk AS (SELECT b.*, count(*) OVER (PARTITION BY b.at, b.gv, b.gv2) AS gk_n FROM b),
  bx AS (
    SELECT bk.*, CASE WHEN agg NOT IN ('count', 'latest') THEN coalesce(jsonb_typeof(bk.x) = 'number', false)
                      ELSE coalesce(jsonb_typeof(bk.x) <> 'null', false) END AS ok,
           CASE WHEN jsonb_typeof(bk.x) = 'number' THEN bk.x::numeric END AS xn,
           CASE WHEN byp IS NOT NULL THEN dense_rank() OVER (PARTITION BY bk.at ORDER BY bk.gk_n DESC, bk.gv COLLATE "C" NULLS LAST,
                                                                 bk.gv2 COLLATE "C" NULLS LAST) END AS rk
      FROM bk),
  ex AS (
    SELECT bx.*, l.lvl, l.gk, l.gk2, l.grk, p.i
      FROM bx
      CROSS JOIN LATERAL (SELECT 'b'::text AS lvl, NULL::text AS gk, NULL::text AS gk2, NULL::bigint AS grk
                          UNION ALL SELECT CASE WHEN bx.rk <= most_groups THEN 'g' ELSE 'o' END, CASE WHEN bx.rk <= most_groups THEN bx.gv END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.gv2 END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.rk END WHERE byp IS NOT NULL) l
      CROSS JOIN LATERAL (SELECT 0 AS i UNION ALL SELECT g.i FROM generate_series(1, np) g(i) WHERE bx.h[g.i] = 1) p),
  ag AS (
    SELECT ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i, count(*) AS n, max(ex.rk) AS mrk,
           CASE agg WHEN 'count' THEN to_jsonb(count(*) FILTER (WHERE ex.ok))
                    WHEN 'sum' THEN to_jsonb(coalesce(sum(ex.xn) FILTER (WHERE ex.ok), 0)::text)
                    WHEN 'most' THEN to_jsonb(max(ex.xn) FILTER (WHERE ex.ok)::text)
                    WHEN 'latest' THEN (array_agg(ex.x ORDER BY ex.e DESC NULLS LAST, CASE WHEN tp IS NULL THEN ex.sq END DESC NULLS LAST, ex.id DESC)
                                          FILTER (WHERE ex.ok))[1]
                    WHEN 'least' THEN to_jsonb(((array_agg(ex.xn ORDER BY ex.xn) FILTER (WHERE ex.ok))[1])::text) END AS v
      FROM ex GROUP BY ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i),
  rw AS (
    SELECT ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk, max(ag.n) FILTER (WHERE ag.i = 0) AS n, max(ag.mrk) AS mrk,
           (array_agg(ag.v) FILTER (WHERE ag.i = 0))[1] AS v,
           coalesce(jsonb_object_agg(ag.i::text, ag.n) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sn,
           coalesce(jsonb_object_agg(ag.i::text, coalesce(ag.v, 'null'::jsonb)) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sv
      FROM ag GROUP BY ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk),
  ro AS (
    SELECT rw.at, rw.lvl, rw.gk, rw.gk2, rw.grk, rw.n, rw.mrk,
           jsonb_build_object('n', rw.n) || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(rw.v, vz)) END AS nv,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sn -> g.i::text, '0'::jsonb) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sa,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sv -> g.i::text, vz) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sva
      FROM rw),
  -- a group's or other's split (and split_v) only with sp; a bucket's split always
  gs AS (
    SELECT ro.*, ro.nv || CASE WHEN np = 0 THEN '{}'::jsonb ELSE jsonb_build_object('split', ro.sa)
                            || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('split_v', ro.sva) END END AS o
      FROM ro WHERE ro.lvl <> 'b'),
  gj AS (SELECT gs.at, jsonb_agg(jsonb_build_object('value', gs.gk)
                                  || CASE WHEN byp2 IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value2', gs.gk2) END || gs.o ORDER BY gs.grk) AS groups,
                count(*) AS k
           FROM gs WHERE gs.lvl = 'g' GROUP BY gs.at),
  oj AS (SELECT gs.at, jsonb_build_object('groups', gs.mrk - most_groups) || gs.o AS o FROM gs WHERE gs.lvl = 'o'),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT 'infinity'::timestamp WHERE u IS NULL)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(
           jsonb_build_object('at', CASE WHEN u IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
                              'n', coalesce(tb.n, 0), 'split', coalesce(tb.sa, z0))
           || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(tb.nv -> 'v', vz), 'split_v', coalesce(tb.sva, zv)) END
           || CASE WHEN byp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(gj.groups, '[]'::jsonb)) END
           || CASE WHEN oj.o IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', oj.o) END ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
         || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM bx WHERE NOT bx.ok)) END,
         sum(greatest(1, coalesce(gj.k, 0) + CASE WHEN oj.o IS NULL THEN 0 ELSE 1 END))
    INTO out, ncell
    FROM s LEFT JOIN ro tb ON tb.at = s.at AND tb.lvl = 'b' LEFT JOIN gj ON gj.at = s.at LEFT JOIN oj ON oj.at = s.at;
  IF byp IS NOT NULL AND ncell > most_cells THEN
    RAISE EXCEPTION 'tally: more than % cells', most_cells USING ERRCODE = '54000';
  END IF;
  RETURN out;
END$$;

CREATE OR REPLACE FUNCTION core_release_marks(recs public.core_release_record[], fit jsonb, rname text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH s AS (SELECT l.code FROM public.core_link_names() l WHERE l.name = 'Supersedes'),
  -- the stage first: nearly every record has none, and then nothing else of it is read
  q AS MATERIALIZED (SELECT h.node AS id, public.core_release_stage(h.node) AS stage FROM (SELECT DISTINCT r.body->>'name' AS kind FROM unnest(recs) r WHERE r.body->>'kind' = 'Type') t
                      CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = t.kind OFFSET 0) h),
  x AS MATERIALIZED (SELECT q.id, q.stage FROM q WHERE q.stage IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = q.id) AND public.core_may_see(q.id)),
  m AS (
    SELECT (w->>'id')::uuid AS id, 'substrate' AS stage, (SELECT jsonb_agg(left(y, 300)) FROM jsonb_array_elements_text(w->'why') y) AS why,
           format('install: %s does not fit %s', f->>'kind', rname) AS source FROM jsonb_array_elements(fit) f, jsonb_array_elements(f->'misfits') w
    UNION ALL SELECT x.id, 'elaborated', (SELECT jsonb_agg('superseded by ' || y.src) FROM (SELECT l.src FROM public.link l, s WHERE l.dst = x.id AND l.kind = s.code
                      AND public.core_may_see(l.src) AND public.core_release_stage(l.src) IS NULL ORDER BY l.src LIMIT 5) y), 'install: rebuilt, ' || rname FROM x WHERE x.stage = 'substrate'
    UNION ALL SELECT x.id, 'marked for deletion', '["nothing links to it but what superseded it"]', 'install: unread, ' || rname FROM x
     WHERE x.stage = 'elaborated' AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = x.id AND l.kind >= 100
                                                     AND NOT EXISTS (SELECT 1 FROM public.link y, s WHERE y.dst = x.id AND y.src = l.src AND y.kind = s.code)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'stage', m.stage, 'why', m.why, 'source', m.source) ORDER BY m.id), '[]') FROM m WHERE m.why IS NOT NULL $$;

CREATE INDEX link_grant_sees ON link_grant (dst, kind, src) INCLUDE (until);   -- who may see a record, its end time with it: the table itself is not read
