-- core/sql/10-upkeep.sql · closure upkeep, for the owner: check, compare (with path counts) and repair. A difference means a bug or a
-- hand edit: raise it, then repair. Meant for a schedule (what runs it is not decided here).
-- Proven by: A15 (planted faults found and fixed: a row deleted, a row added, a wrong path count; readers do not notice;
-- never TRUNCATE: it stops every read for the whole rebuild; a repair must end with fresh statistics).
-- A2's compare ignored path counts and missed a wrong count; this one does not.
SET ROLE core_owner;

-- core_closure_check(): how many closure rows fail the one-step rule. 0 means closure is right. Takes no lock: one statement
-- sees link and closure at the same moment. It needs no walk of the graph (A15's one-step check), so its cost does not grow
-- with the number of parallel routes. The rule: a row is right when
--   paths(node, anc) = [node is directly linked to anc] + the sum of paths(m, anc) over every m that node is directly linked to.
-- With no cycle in the links (04 refuses them) only the true closure satisfies this for every row.
-- It says WHETHER closure is wrong, not exactly where: one wrong row also fails the rows that are computed from it.
CREATE FUNCTION core_closure_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH e AS MATERIALIZED (SELECT q.kind, q.node, q.anc, sum(q.k)::bigint AS paths FROM (
      SELECT l.kind, l.src AS node, l.dst AS anc, 1::bigint AS k FROM public.link l WHERE l.kind IN (1, 5)
      UNION ALL
      SELECT l.kind, l.src, c.anc, c.paths FROM public.link l JOIN public.closure c ON c.node = l.dst AND c.kind = l.kind WHERE l.kind IN (1, 5)) q
    GROUP BY 1, 2, 3)
  SELECT count(*) FROM public.closure c FULL JOIN e ON c.kind = e.kind AND c.node = e.node AND c.anc = e.anc WHERE c.paths IS DISTINCT FROM e.paths
$$;

-- core_closure_rebuilt(): what closure must be, from the links alone, with path counts. It follows every path once, so its cost
-- grows with the sum of all path counts: fine for groups and collections as people build them (A15: 1.1 s for 659,000 rows),
-- not for a graph with millions of parallel routes. The diff and the repair below both read it.
CREATE FUNCTION core_closure_rebuilt() RETURNS TABLE (kind smallint, node uuid, anc uuid, paths bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE up(kind, node, anc) AS (
    SELECT l.kind, l.src, l.dst FROM public.link l WHERE l.kind IN (1, 5)
    UNION ALL                                    -- every path, so the paths can be counted
    SELECT up.kind, up.node, l.dst FROM up JOIN public.link l ON l.kind = up.kind AND l.src = up.anc)
  SELECT up.kind, up.node, up.anc, count(*)::bigint FROM up GROUP BY 1, 2, 3
$$;

-- core_closure_diff(): exactly the rows that are wrong, missing (stored is NULL) or extra (expected is NULL). No lock.
CREATE FUNCTION core_closure_diff() RETURNS TABLE (kind smallint, node uuid, anc uuid, stored bigint, expected bigint)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(c.kind, r.kind), coalesce(c.node, r.node), coalesce(c.anc, r.anc), c.paths, r.paths
  FROM public.closure c FULL JOIN public.core_closure_rebuilt() r ON c.kind = r.kind AND c.node = r.node AND c.anc = r.anc
  WHERE c.paths IS DISTINCT FROM r.paths
$$;

-- core_closure_repair(): rebuild from the links alone, then fix only the rows that differ. Returns how many rows it changed.
-- It takes both write locks first (7001 member, 7005 in): member and in writes wait for it; reads never do.
-- (A15: 7.4 s at 659,000 rows beside readers.)
CREATE FUNCTION core_closure_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  PERFORM pg_advisory_xact_lock(7001); PERFORM pg_advisory_xact_lock(7005);
  DROP TABLE IF EXISTS pg_temp.core_closure_rb;
  CREATE TEMP TABLE core_closure_rb ON COMMIT DROP AS SELECT r.kind, r.node, r.anc, r.paths FROM public.core_closure_rebuilt() r;
  DELETE FROM public.closure c WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_closure_rb r WHERE r.kind = c.kind AND r.node = c.node AND r.anc = c.anc);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.closure AS c (node, kind, anc, paths) SELECT r.node, r.kind, r.anc, r.paths FROM pg_temp.core_closure_rb r
    ON CONFLICT (node, kind, anc) DO UPDATE SET paths = EXCLUDED.paths WHERE c.paths <> EXCLUDED.paths;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.closure;                        -- a repaired table needs fresh statistics, or membership writes crawl (A15 run 1)
  RETURN a + b;
END$$;
