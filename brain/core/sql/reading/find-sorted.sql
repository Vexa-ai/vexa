-- The sorted find: the same set as core_find (reading/find.sql), in the order of its last write (f NULL) or of the record field f:
-- present before absent, times by time before all else, then text in byte order, then seq; each flipped when up. Two ways, the same
-- answer in the same order:
--   sort   a caller, or a scope, that reaches few records of the kind: the candidates (core_find_cands) are sorted
--   walk   a caller who reaches many: the records under the caller's keys are gone through from the front of the order (core_find_walk),
--          for the last write, and for a field the kind's Type lists once its entries are made (reading/index-fields.sql)
-- Refused (54000) when neither can answer: more than `most` candidates to sort, and no walk or `most` of them judged on one. Never a
-- list cut short.
SET ROLE core_owner;

-- The next n records of a kind under the keys ks in the order of their last write (f NULL) or of a listed field, past a place in that order:
-- each key's next n from sort_key, merged (a record under two keys is one). A place is (h, e, v, seq) as core_find_sorted gives it.
CREATE FUNCTION core_find_walk(ks uuid[], kind text, f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, n int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_variable
DECLARE q text; dir text := CASE WHEN up THEN '' ELSE ' DESC' END; past text := CASE WHEN up THEN '>' ELSE '<' END;
BEGIN
  -- the last write is the field '': no text, its time in e, so a place (true, e, '', seq) is (false, e, '', seq) there. The first
  -- comparison is the one the index can find; the second is the order itself, on the whole text
  IF f IS NULL THEN f := ''; ah := CASE WHEN ah IS NOT NULL THEN false END; av := NULL; END IF;
  q := 'SELECT o.node, o.seq, o.v IS NOT NULL AS h, o.e, o.v FROM public.sort_key o WHERE o.key = kk.id AND o.kind = $1 AND o.field = $2'
    || CASE WHEN ah IS NULL THEN '' ELSE format(
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(left(o.v, 200), '''')) %s= ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce(left($5, 200), ''''))'
         ' AND ((o.v IS NOT NULL), (o.e IS NOT NULL), coalesce(o.e, 0), coalesce(o.v, ''''), o.seq) %s ($3, $4 IS NOT NULL, coalesce($4, 0), coalesce($5, ''''), $6)', past, past) END
    || replace(' ORDER BY (o.v IS NOT NULL)@, (o.e IS NOT NULL)@, coalesce(o.e, 0)@, coalesce(left(o.v, 200), '''')@, coalesce(o.v, '''')@, o.seq@ LIMIT $7', '@', dir);
  q := 'SELECT DISTINCT y.node, y.seq, y.h, y.e, y.v FROM unnest($8) kk(id), LATERAL (' || q || ') y';
  q := 'SELECT z.node, z.seq, ' || CASE WHEN f = '' THEN 'true, z.e, NULL::text' ELSE 'z.h, z.e, z.v' END || ' FROM (' || q || ') z'
    || replace(' ORDER BY z.h@, (z.e IS NOT NULL)@, coalesce(z.e, 0)@, coalesce(z.v, '''') COLLATE "C"@, z.seq@ LIMIT $7', '@', dir);
  RETURN QUERY EXECUTE q USING kind, f, ah, ae, av, aseq, n, ks;
END$$;

CREATE FUNCTION core_find_sorted(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                                 f text, ah boolean, ae numeric, av text, aseq bigint, up boolean, lim int, most int)
RETURNS TABLE (id uuid, seq bigint, h boolean, e numeric, v text) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; ks uuid[]; cand_ids uuid[]; cand_seqs bigint[];
        ids uuid[]; seqs bigint[]; has boolean[]; epochs numeric[]; texts text[]; n_ids int; p int := 1; block int; got int := 0; hits int[]; order_at int[]; ordered_ids uuid[];
        stride int; slow boolean := false; kw bigint[] := public.core_search_words(ARRAY['#kind:' || kind]);
        walks boolean; turn int; judged bigint := 0; passed bigint := 0;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(most, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(public.core_terms(words)), 0) = 0) THEN RETURN; END IF;
  ks := public.core_find_scope(me, inside, held, ended);
  IF ks IS NULL THEN RETURN; END IF;
  walks := words IS NULL AND kind IS NOT NULL
           AND CASE WHEN f IS NULL THEN ah IS NULL OR (ah AND ae IS NOT NULL AND coalesce(av, '') = '' AND aseq IS NOT NULL)
                    ELSE (ah IS NULL OR aseq IS NOT NULL) AND f = ANY (public.core_order_fields(kind)) END;
  -- 1 a short walk (20 x lim records), 2 the sort, 3 the long walk, when there is too much to sort. Each goes on where the one before ended.
  -- The short walk is left out for a caller who reaches no more than 500 records of the kind, and for a condition with a range of its own.
  turn := CASE WHEN walks AND (CASE WHEN kind IS NOT NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END) IS NULL
                AND (SELECT count(*) FROM (SELECT 1 FROM unnest(ks) kk(id) JOIN public.sort_key o
                                             ON o.key = kk.id AND o.kind = core_find_sorted.kind AND o.field = '' LIMIT 501) few) > 500
               THEN 1 ELSE 2 END;
  LOOP
    WHILE turn <> 2 AND (turn = 3 OR passed < 20 * lim) LOOP
      IF judged >= most OR passed >= 20::bigint * most THEN
        RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
      END IF;
      block := least(greatest(2 * lim, 32) * (1 + passed / 1000), 5000);
      SELECT array_agg(w.x ORDER BY w.i), array_agg(w.s ORDER BY w.i), array_agg(w.h ORDER BY w.i), array_agg(w.e ORDER BY w.i), array_agg(w.v ORDER BY w.i)
        INTO ids, seqs, has, epochs, texts FROM public.core_find_walk(ks, kind, f, ah, ae, av, aseq, up, block) WITH ORDINALITY w(x, s, h, e, v, i);
      n_ids := coalesce(cardinality(ids), 0); passed := passed + n_ids;
      EXIT WHEN n_ids = 0;
      ah := has[n_ids]; ae := epochs[n_ids]; av := texts[n_ids]; aseq := seqs[n_ids];
      -- the caller's candidates, as the sort has them: their row of the search table holds the kind under one of the caller's keys
      order_at := ARRAY(SELECT c.i FROM unnest(ids) WITH ORDINALITY c(x, i)
                    WHERE EXISTS (SELECT 1 FROM public.search_doc d WHERE d.node = c.x AND d.keys && ks AND d.words @> kw) ORDER BY c.i);
      IF cardinality(order_at) > 0 THEN
        judged := judged + cardinality(order_at);
        hits := public.core_find_judge(ARRAY(SELECT c.x FROM unnest(ids) WITH ORDINALITY c(x, i) WHERE c.i = ANY (order_at) ORDER BY c.i),
                                      cond, inside, held, hk, ended, lim - got);
        RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v FROM unnest(ids, seqs, has, epochs, texts) WITH ORDINALITY u(x, s, h, e, v, k)
                      WHERE u.k = ANY (ARRAY(SELECT order_at[j] FROM unnest(hits) j)) ORDER BY u.k;
        got := got + cardinality(hits);
      END IF;
      EXIT WHEN got >= lim OR n_ids < block;
    END LOOP;
    IF got >= lim OR (turn <> 2 AND n_ids < block) THEN RETURN; END IF;    -- enough, or the end of the order
    turn := 2; order_at := NULL;
    SELECT array_agg(c.node ORDER BY c.i), array_agg(c.seq ORDER BY c.i) INTO cand_ids, cand_seqs
      FROM public.core_find_cands(ks, kind, words, cond, NULL, true, most + 1) WITH ORDINALITY c(seq, node, i);
    IF coalesce(cardinality(cand_ids), 0) > most THEN
      IF walks THEN turn := 3; CONTINUE; END IF;
      RAISE EXCEPTION 'find: more than % candidates to sort', most USING ERRCODE = '54000';
    END IF;
    IF cand_ids IS NULL THEN RETURN; END IF;
    EXIT;
  END LOOP;
  -- few of the set seen by the caller (fewer than 16 of 64 spread over it): the access check runs on the whole set first and only what the
  -- caller may see is read on; else it runs block by block below. The answer is the same: core_access judges each id on its own
  IF cardinality(cand_ids) > 256 THEN
    stride := cardinality(cand_ids) / 64;
    IF (SELECT count(*) FROM public.core_access(ARRAY(SELECT c.x FROM unnest(cand_ids) WITH ORDINALITY c(x, i) WHERE c.i % stride = 0))) < 16 THEN
      SELECT array_agg(c.x ORDER BY c.i), array_agg(c.s ORDER BY c.i) INTO cand_ids, cand_seqs
        FROM unnest(cand_ids, cand_seqs) WITH ORDINALITY c(x, s, i), public.core_access(cand_ids) a WHERE a.id = c.x;
      IF cand_ids IS NULL THEN RETURN; END IF;
    END IF;
  END IF;
  -- (1) the order key of every candidate: h, then e present (en) and e, then v, then seq, each coalesced so that one comparison of
  -- the five gives both the order and the place past the cursor; f NULL orders by the last write (node.at). j is the value at f,
  -- read from ONE parse of the record: h = j ->> is not NULL; v = j's text as ->> gives it (jt); e = the time it says: a string by
  -- core_time_epoch, a number from the json text by core_epoch (jsonb would write 1e3 as 1000); anything else has no time. The record is read as b2_json reads it: text whose first character after spaces is {
  -- and that is jsonb. The first try casts it straight (one parse); if any record of the set passes the { check and is no jsonb, the
  -- cast fails and the statement runs again with b2_json itself on each record, so the keys are b2_json's either way. The { check
  -- reads the first 64 characters only (the whole text only when those are all spaces). Each level is OFFSET 0: every value worked
  -- out once, and only for the candidates. The keys are kept as they come; (2) orders them
  LOOP
    BEGIN
      SELECT array_agg(m.x), array_agg(m.s), array_agg(m.h), array_agg(m.e), array_agg(m.v)   -- one aggregate: the same order in each
        INTO ids, seqs, has, epochs, texts FROM (
          SELECT k.x, k.s, k.h, k.e, k.v, k.e IS NOT NULL AS en, coalesce(k.e, 0) AS ec, coalesce(k.v, '') COLLATE "C" AS vc FROM (
            SELECT b.x, b.s, CASE WHEN f IS NULL THEN true ELSE b.jt IS NOT NULL END AS h,
                   CASE WHEN f IS NULL THEN extract(epoch FROM b.at)
                        WHEN b.jk = 'string' THEN public.core_time_epoch(b.jt)
                        WHEN b.jk = 'number' THEN public.core_epoch(b.body::json -> f) END AS e,
                   b.jt AS v
              FROM (SELECT j.x, j.s, j.at, j.body, j.j #>> '{}' AS jt, jsonb_typeof(j.j) AS jk FROM (
                      SELECT t.x, t.s, t.at, t.body,
                             CASE WHEN f IS NULL THEN NULL
                                  WHEN slow THEN public.b2_json(t.body) -> f
                                  WHEN left(ltrim(substr(t.body, 1, 64)), 1) = '{'
                                    OR (ltrim(substr(t.body, 1, 64)) = '' AND left(ltrim(t.body), 1) = '{') THEN t.body::jsonb -> f END AS j
                        FROM (SELECT c.x, c.s, n.at, n.body FROM unnest(cand_ids, cand_seqs) c(x, s), public.node n WHERE n.id = c.x OFFSET 0) t
                      OFFSET 0) j
                    OFFSET 0) b
            OFFSET 0) k) m
         WHERE ah IS NULL
            OR (up AND (m.h, m.en, m.ec, m.vc, m.s) > (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq))
            OR (NOT up AND (m.h, m.en, m.ec, m.vc, m.s) < (ah, ae IS NOT NULL, coalesce(ae, 0), coalesce(av, '') COLLATE "C", aseq));
      EXIT;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN   -- a text that starts with { and is no jsonb: b2_json reads it
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
  n_ids := coalesce(cardinality(ids), 0);
  block := greatest(2 * lim, 32);
  -- (2) from the front of the order: the keys are sorted once for the first block (a bounded sort, no record read again) and once
  -- whole if a later block is needed; ordered_ids has the ids in that order. Then the filters on a block at a time, twice the size each time,
  -- until lim match or none is left. No statement reads the candidate arrays by position per entry (each such read costs a copy of
  -- the array); they are matched by position instead.
  WHILE p <= n_ids AND got < lim LOOP
    IF order_at IS NULL OR cardinality(order_at) < least(p + block - 1, n_ids) THEN
      order_at := ARRAY(
        SELECT u.i FROM unnest(has, epochs, texts, seqs) WITH ORDINALITY u(h, e, v, s, i)
         ORDER BY CASE WHEN up THEN NOT u.h ELSE u.h END DESC, CASE WHEN up THEN u.e IS NULL ELSE u.e IS NOT NULL END DESC,
                  CASE WHEN up THEN -coalesce(u.e, 0) ELSE coalesce(u.e, 0) END DESC,
                  CASE WHEN up THEN NULL ELSE coalesce(u.v, '') COLLATE "C" END DESC, CASE WHEN up THEN coalesce(u.v, '') COLLATE "C" END,
                  CASE WHEN up THEN -u.s ELSE u.s END DESC
         LIMIT CASE WHEN order_at IS NULL THEN block ELSE n_ids END);
      ordered_ids := ARRAY(SELECT s.x FROM unnest(order_at) WITH ORDINALITY o(k, n), unnest(ids) WITH ORDINALITY s(x, k) WHERE s.k = o.k ORDER BY o.n);
    END IF;
    hits := ARRAY(SELECT j + p - 1 FROM unnest(public.core_find_judge(ordered_ids[p:p + block - 1], cond, inside, held, hk, ended, lim - got)) j);
    IF cardinality(hits) > 0 THEN
      RETURN QUERY SELECT u.x, u.s, u.h, u.e, u.v
                     FROM unnest(hits) WITH ORDINALITY j(n, o), unnest(order_at) WITH ORDINALITY q(k, n),
                          unnest(ids, seqs, has, epochs, texts) WITH ORDINALITY u(x, s, h, e, v, k)
                    WHERE q.n = j.n AND u.k = q.k ORDER BY j.o;
    END IF;
    got := got + cardinality(hits); p := p + block; block := block * 2;
  END LOOP;
END$$;

GRANT EXECUTE ON FUNCTION
  core_find_sorted(text, text, jsonb, uuid, uuid, smallint, boolean, text, boolean, numeric, text, bigint, boolean, int, int)
 TO core_app;
