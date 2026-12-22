-- deploy/migrations/69.sql · step 68 -> 69 (core/sql/43-page-path.sql, 13 Dec 2026): a node read that names fact kinds probes the kind
-- index. core_node_page re-bodied, same signature, settings, grants and answers (the same facts, newest first by id, below before, at
-- most lim, fact_see's filter). With kinds, it counts the node's facts of those kinds in fact_kind_newest (node, kind, at, id) (step 63),
-- at most 256 entries; fewer than 256: it reads them from that index and sorts them by id, so a kind far back is found without
-- walking the node's newer facts. 256 or more, or no kinds: the walk of fact_pkey (node, id) newest first, as before.
-- PG 17, one node of 150,000 facts, a kind with 30 facts that are the oldest, facts_limit 1, the whole call: 4,327 buffers, 23 ms ->
-- 39 buffers, 0.5 ms; a kind the node has none of: 4,330 buffers, 24 ms -> 37, 0.5 ms; a dense kind (75,000) and no kinds: as before.
-- NODATA: one function body (CREATE OR REPLACE); no table, column, index or trigger; nothing stored is written. Code of step 56 on
-- runs on it unchanged.
-- Undo: the step-68 body of core_node_page (core/sql/43-page-path.sql at step 68).
-- from_sql: 7c78af6fed42e4dd
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- step 69 (13 Dec 2026): with kinds, when the node has fewer than 256 facts of them (counted in the kind index, fact_kind_newest
  -- (node, kind, at, id), at most 256 entries read), those facts are read from that index and sorted by id: the same answer, however far
  -- back they are. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds)
                                                  ORDER BY f.node, f.body->>'kind', f.at, f.id LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;
