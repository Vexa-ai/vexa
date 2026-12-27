-- find: the records of one set, newest first or by a field.
-- The set is a kind, words, a condition (reading/conditions.sql) and a scope. Candidates come from the search index, the search queue, or the
-- order index when the condition bounds a listed field; the filters after that are the same: scope, sight (core_access), ends, the whole
-- condition. A scope is one of:
--   inside a collection   the caller must see it, and then sees all in it, at any depth
--   held by a group       the caller must be it or in it; only nodes it has a live grant on
--   neither               everything under the caller's own keys (core_find_keys)
SET ROLE core_owner;

-- The caller's own keys: itself, its groups, "all", and the collections they hold a grant on. A brain keeps every version of a setup, and
-- each is a collection its readers hold a grant on, so a search of all keys would look under every version there ever was. The setups that
-- landed on the caller's side and gave way to a newer version there are left out. What is filed in nothing else is then found only with
-- "inside" (or by its id), and with the ended records (gone), where nothing is left out. A Collection that landed stays: people file in it.
CREATE FUNCTION core_find_keys(me uuid, gone boolean) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE side uuid[] := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                             UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
BEGIN
  RETURN side || ARRAY(
    SELECT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (side)
       AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                     AND (a.until IS NULL OR a.until > now()))
    EXCEPT (SELECT x.dst FROM public.link_other x WHERE x.src = ANY (side) AND x.kind = 110 AND gone IS NOT TRUE
              AND NOT EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = x.dst AND h.kind = 'Collection')
            EXCEPT SELECT d.setup FROM public.landed d WHERE d.scope = ANY (side)));
END$$;

-- By seq, newest first. One call passes over at most `scan` entries a key: that bounds how much one read answers, never how much is
-- seen. When it stops early, a last line with id NULL carries the seq where it stopped, and the next call reads on from there.
CREATE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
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
    ks := public.core_find_keys(me, ended);
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its index range is the candidates (reading/index-fields.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(ks, kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF words IS NOT NULL AND public.core_find_doc_on() THEN   -- the search table (reading/find-doc.sql): the same candidates
    SELECT array_agg(d.node ORDER BY d.i), array_agg(d.seq ORDER BY d.i) INTO cn, cs FROM (
      SELECT d0.node, d0.seq, d0.i FROM public.core_find_doc(ks, t1 || more, below, up) WITH ORDINALITY d0(seq, node, i)
       WHERE fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = d0.node AND (ff.body ->> 'kind') = fx)
       ORDER BY d0.i LIMIT scan) d;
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
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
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

-- Which of these the caller gets, by their place in ids: the first lim that lie in the scope, are visible, not ended, and fit the condition.
CREATE FUNCTION core_find_judge(ids uuid[], cond jsonb, inside uuid, held uuid, hk smallint, ended boolean, fk text[], res text[], lim int)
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

-- The next n records of a kind under the keys ks in the order of their last write (f NULL) or of a filled field, past a place in that order:
-- each key's next n from sort_key, merged (a record under two keys is one). A place is (h, e, v, seq) as core_find_sorted gives it. Until
-- the last-write entries are filled, the last write is read from every record of the kind, seen by the caller or not.
CREATE FUNCTION core_find_walk(ks uuid[], kind text, f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, n int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE q text; dir text := CASE WHEN up THEN '' ELSE ' DESC' END; past text := CASE WHEN up THEN '>' ELSE '<' END;
BEGIN
  IF f IS NULL AND NOT EXISTS (SELECT 1 FROM public.sort_key_fill d WHERE d.done) THEN
    -- the place is in seconds, as the caller got it; the millisecond beside it lets the index find it
    q := 'SELECT h.node, h.seq, true, extract(epoch FROM h.at), NULL::text FROM public.node_head h WHERE h.kind = $1'
      || CASE WHEN ah IS NULL THEN '' ELSE format(' AND h.at %s= to_timestamp($4::float8) %s interval ''1 millisecond'' AND (extract(epoch FROM h.at), h.seq) %s ($4, $6)',
                                                  past, CASE WHEN up THEN '-' ELSE '+' END, past) END
      || replace(' ORDER BY h.at@, h.seq@ LIMIT $7', '@', dir);
    RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n;
    RETURN;
  END IF;
  -- the last write is the field '': no text, its time in e, so a place (true, e, '', seq) is (false, e, '', seq) there. The first
  -- comparison is the one the index can find; the second is the order itself, on the whole text
  IF f IS NULL THEN f := ''; ah := CASE WHEN ah IS NOT NULL THEN false END; av := NULL; END IF;
  q := 'SELECT o.node, o.seq, o.v IS NOT NULL AS h, o.e, o.v FROM public.sort_key o WHERE o.key = kk.id AND o.kind = $1 AND o.field = $2 AND o.state = 0'
    || CASE WHEN ah IS NULL THEN '' ELSE format(
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(left(o.v, 200), '''')) %s= ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce(left($5, 200), ''''))'
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(o.v, ''''), o.seq) %s ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce($5, ''''), $6)', past, past) END
    || replace(' ORDER BY (o.v IS NOT NULL)@, (o.e IS NOT NULL)@, coalesce(o.e, 0)@, coalesce(left(o.v, 200), '''')@, coalesce(o.v, '''')@, o.seq@ LIMIT $7', '@', dir);
  q := 'SELECT DISTINCT y.node, y.seq, y.h, y.e, y.v FROM unnest($8) kk(id), LATERAL (' || q || ') y';
  q := 'SELECT z.node, z.seq, ' || CASE WHEN f = '' THEN 'true, z.e, NULL::text' ELSE 'z.h, z.e, z.v' END || ' FROM (' || q || ') z'
    || replace(' ORDER BY z.h@, (z.e IS NOT NULL)@, coalesce(z.e, 0)@, coalesce(z.v, '''') COLLATE "C"@, z.seq@ LIMIT $7', '@', dir);
  RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n, ks;
END$$;

-- The same set in the order of its write time (f NULL) or of the record field f: present before absent, times by time before all else, then
-- text in byte order, then seq; each flipped when up. Two ways, the same answer in the same order:
--   sort   a caller, or a scope, that reaches few records of the kind: the keys of all of them are sorted
--   walk   a caller who reaches many: the records under the caller's keys are gone through from the front of the order (core_find_walk).
--          For the last write, and for a field the kind's Type lists once its index is filled (reading/index-fields.sql)
-- Refused (54000) when neither can answer: more than `most` candidates to sort, and no walk or `most` of them judged on one. Never a list
-- cut short.
CREATE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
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
    ks := public.core_find_keys(me, ended);
  END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  walks := words IS NULL AND kind IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_search_fill fl WHERE fl.done)
           AND CASE WHEN f IS NULL THEN public.core_heads_filled() AND (ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL))
                    ELSE (ah IS NULL OR aseq IS NOT NULL) AND f = ANY (public.core_order_fields(kind))
                         AND public.core_sort_kind_done(core_find_sorted.kind) END;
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
        INTO sx, ss, sh, se, sv FROM public.core_find_walk(ks, kind, f, ah, ae, av, aseq, up, blk) WITH ORDINALITY w(x, s, h, e, v, i);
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
        FROM public.core_order_cands(ks, kind, ofld, cond, NULL, true, most + 1) WITH ORDINALITY o(seq, node, i);
    ELSIF words IS NOT NULL AND public.core_find_doc_on() THEN   -- the search table: the same candidates
      SELECT array_agg(d.node ORDER BY d.i), array_agg(d.seq ORDER BY d.i) INTO cn, cs
        FROM (SELECT * FROM public.core_find_doc(ks, t1 || more, NULL, true) WITH ORDINALITY d0(seq, node, i) LIMIT most + 1) d;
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

-- Words only: at most 500, newest first; no words, no answer. Kept for older API code.
CREATE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id FROM public.core_find(NULL, q, NULL, NULL, NULL, NULL, false, NULL, false,
                                    CASE WHEN cardinality(public.core_terms(q)) > 0 THEN least(greatest(coalesce(lim, 20), 0), 500) ELSE 0 END,
                                    2000) f WHERE f.id IS NOT NULL
$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
  core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int),
  core_search(text, int)
 TO core_app;
