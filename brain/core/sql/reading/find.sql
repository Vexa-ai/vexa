-- find: the records of one set that the caller may see now, newest first.
-- The set is a kind, words, a condition (reading/conditions.sql) and a scope. Two steps, each one function:
--   core_find_cands   the candidates: the search table (reading/search-doc.sql), or the field index (made in reading/index-fields.sql, read through reading/order-read.sql)
--                     when the condition bounds a field the kind's Type lists
--   core_find_judge   which candidates the caller gets: in the scope, seen now (core_access, the one function of the rights),
--                     not ended, and passing the whole condition
-- A scope is one of:
--   inside a collection   the caller must see it, and then sees all in it, at any depth
--   held by a group       the caller must be it or in it; only records it has a live grant on
--   neither               everything under the caller's own keys (core_find_keys)
-- The sorted find (reading/find-sorted.sql) takes the same two steps.
SET ROLE core_owner;

-- The caller's own keys: itself, its groups, "all", and the collections they hold a grant on. A brain keeps every version of a setup, and
-- each is a collection its readers hold a grant on, so a search of all keys would look under every version there ever was. The setups that
-- landed on the caller's side and gave way to a newer version there are left out. What is filed in nothing else is then found only with
-- "inside" (or by its id), and with the ended records (ended), where nothing is left out. A Collection that landed stays: people file in it.
CREATE FUNCTION core_find_keys(me uuid, ended boolean) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE side uuid[] := ARRAY(SELECT me UNION SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
                             UNION SELECT '00000000-0000-0000-0000-000000000001'::uuid);
BEGIN
  RETURN side || ARRAY(
    SELECT cg.dst FROM public.cgrant cg WHERE cg.src = ANY (side)
       AND EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst
                     AND (a.until IS NULL OR a.until > now()))
    EXCEPT (SELECT x.dst FROM public.link_other x WHERE x.src = ANY (side) AND x.kind = 110 AND ended IS NOT TRUE
              AND NOT EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = x.dst AND h.kind = 'Collection')
            EXCEPT SELECT d.setup FROM public.landed d WHERE d.scope = ANY (side)));
END$$;

-- The keys a find reads under, or NULL when the caller may not read that scope: one key for a scope, else the caller's own.
CREATE FUNCTION core_find_scope(me uuid, inside uuid, held uuid, ended boolean) RETURNS uuid[] LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN inside IS NOT NULL THEN CASE WHEN public.core_may_see(inside) THEN ARRAY[inside] END
              WHEN held IS NOT NULL THEN CASE WHEN held = ANY (public.core_groups()) THEN ARRAY[held] END
              ELSE public.core_find_keys(me, ended) END
$$;

-- The candidates under the keys ks: past `below` in seq order (up: ascending, else newest first), at most n. Three ways, none reading
-- every record of the kind:
--   a field    a condition bounds a field the kind's Type lists: that field's range under each key (core_order_cands); its price is the
--              entries in the range, so an eq on a rare value costs about the page and a wide range about the range
--   a kind     no words: each key's next n records of the kind (sort_key_kind), merged; its price is the page under each key
--   words      the search table: the records holding every word, and the kind; its price is the GIN entries of the caller's matches,
--              then the n answered (core_find_doc)
-- Each gives a superset of the answer; core_find_judge decides.
CREATE FUNCTION core_find_cands(ks uuid[], kind text, words text, cond jsonb, below bigint, up boolean, n int)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE f text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
BEGIN
  IF f IS NOT NULL THEN
    RETURN QUERY SELECT o.seq, o.node FROM public.core_order_cands(ks, kind, f, cond, below, up, n) o;
  ELSIF kind IS NOT NULL AND words IS NULL AND up THEN
    RETURN QUERY SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = kk.id AND o.kind = core_find_cands.kind AND o.field = ''
           AND o.seq > coalesce(below, 0) ORDER BY o.seq LIMIT n) y
      ORDER BY y.seq LIMIT n;
  ELSIF kind IS NOT NULL AND words IS NULL THEN
    RETURN QUERY SELECT DISTINCT ON (y.seq) y.seq, y.node FROM unnest(ks) kk(id), LATERAL (
        SELECT o.seq, o.node FROM public.sort_key o WHERE o.key = kk.id AND o.kind = core_find_cands.kind AND o.field = ''
           AND o.seq < coalesce(below, 9223372036854775807) ORDER BY o.seq DESC LIMIT n) y
      ORDER BY y.seq DESC LIMIT n;
  ELSE
    RETURN QUERY SELECT d.seq, d.node
      FROM public.core_find_doc(ks, public.core_terms(words) || CASE WHEN kind IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE ARRAY['#all'] END,
                                below, up, n) d;
  END IF;
END$$;

-- Which of ids the caller gets, by their place in ids: the first lim that lie in the scope, are seen now, are not ended (but with ended),
-- and pass the condition. Each id is judged on its own, so a block of ids gives the same answer as all of them at once. The condition
-- reads the record as b2_json does, parsed once: the straight cast is tried first, and where a record starts with { and is no jsonb the
-- block is judged again with b2_json itself on each.
CREATE FUNCTION core_find_judge(ids uuid[], cond jsonb, inside uuid, held uuid, hk smallint, ended boolean, lim int)
RETURNS int[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE fk text[] := public.core_where_fact_kinds(cond); res text[]; slow boolean := false;
BEGIN
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  LOOP
    BEGIN
      RETURN ARRAY(
        SELECT k.i FROM (
          SELECT c.x, c.i, v.body, a.chg FROM unnest(ids) WITH ORDINALITY c(x, i), public.core_access(ids) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND g.kind = coalesce(hk, g.kind) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))
          OFFSET 0) k,
          LATERAL (SELECT CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END AS j) r
         WHERE cond IS NULL
            OR public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(r.j, k.x, fk, k.chg, res) ELSE r.j END,
                                    k.body, cond, now())
         ORDER BY k.i LIMIT lim);
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true;
    END;
  END LOOP;
END$$;

-- By seq, newest first (up: oldest first). One call passes over at most `scan` candidates: that bounds what one read costs, never what
-- is seen. When it stops early, a last line with id NULL carries the seq where it stopped, and the next call reads on from there.
CREATE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; ks uuid[]; cand_ids uuid[]; cand_seqs bigint[];
        got int[]; p int := 1; block int; n int := 0;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(public.core_terms(words)), 0) = 0) THEN RETURN; END IF;
  ks := public.core_find_scope(me, inside, held, ended);
  IF ks IS NULL THEN RETURN; END IF;
  SELECT array_agg(c.node ORDER BY c.i), array_agg(c.seq ORDER BY c.i) INTO cand_ids, cand_seqs
    FROM public.core_find_cands(ks, kind, words, cond, below, up, scan) WITH ORDINALITY c(seq, node, i);
  IF cand_ids IS NULL THEN RETURN; END IF;
  -- judged from the front, a block at a time (twice lim, at least 32, doubling), until lim pass or none is left
  block := greatest(2 * least(lim, cardinality(cand_ids)), 32);
  WHILE p <= cardinality(cand_ids) AND n < lim LOOP
    got := public.core_find_judge(cand_ids[p:p + block - 1], cond, inside, held, hk, ended, lim - n);
    RETURN QUERY SELECT cand_ids[p + j - 1], cand_seqs[p + j - 1] FROM unnest(got) j;
    n := n + cardinality(got); p := p + block; block := 2 * block;
  END LOOP;
  IF n < lim AND cardinality(cand_ids) = scan THEN RETURN QUERY SELECT NULL::uuid, cand_seqs[scan]; END IF;
END$$;

-- Words only: at most 500, newest first; no words, no answer.
CREATE FUNCTION core_search(q text, lim int) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id FROM public.core_find(NULL, q, NULL, NULL, NULL, NULL, false, NULL, false,
                                    CASE WHEN cardinality(public.core_terms(q)) > 0 THEN least(greatest(coalesce(lim, 20), 0), 500) ELSE 0 END,
                                    2000) f WHERE f.id IS NOT NULL
$$;

GRANT EXECUTE ON FUNCTION
  core_find(text, text, jsonb, uuid, uuid, smallint, boolean, bigint, boolean, int, int),
  core_search(text, int)
 TO core_app;
