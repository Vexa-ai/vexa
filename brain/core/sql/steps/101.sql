-- deploy/migrations/101.sql . step 100 -> 101 (core/sql/90-search-drop.sql, search-drop, 17 Dec 2026), **NODATA**: speed.
-- search_grant (its delete branch) and search_in_drop re-bodied in place, same signatures, settings, owner and grants: when a key
-- no longer reaches a node, its search entries of that node are deleted by (key, node) through search_idx_node, instead of splitting
-- the node's body into terms and deleting one entry per term. Same guards, same pair locks, the node still locked FOR SHARE.
-- It also drops entries of that key and node whose term the body no longer has (none, normally: search_body deletes lost terms
-- under every key): fewer entries under a key that lost the node, never more. No table, index, trigger or row is changed by the step.
-- bench (pg17, search_idx 11 M rows): 20 000-word body 52 -> 18 ms per removed key, 300-word body 3.9 -> 0.6 ms.
-- Code: no brain-api change; any code of steps 56..101 runs on it.
-- Undo: search_grant and search_in_drop as core/sql/88-search-queue.sql has them.
-- from_sql: 689354044baac8d1
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    -- step 93: '#all' there means every term is there, or the pair is queued already (the drain, the fill and the repair add '#all'
    -- only with every term of the body they read, in one statement; search_body queues every key of a node whose body gained terms)
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    IF public.core_search_queues() THEN
      INSERT INTO public.search_pending (key, node) VALUES (s, d) ON CONFLICT DO NOTHING;   -- step 98: core_search_drain adds the entries
    ELSE
      SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
      INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
        ON CONFLICT (key, term, node) DO NOTHING;
    END IF;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    PERFORM 1 FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE node = d AND key = s;   -- step 101: by (key, node), not one term at a time
    DELETE FROM public.search_pending WHERE key = s AND node = d;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION search_in_drop() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, b)
     FROM (SELECT DISTINCT (hashtext(anc::text || ':' || node::text) & 255) AS b FROM dropped WHERE kind = 5 ORDER BY 1) x;
  PERFORM 1 FROM public.node n WHERE n.id IN (SELECT node FROM dropped WHERE kind = 5) ORDER BY n.id FOR SHARE;
  DELETE FROM public.search_idx s USING (
      SELECT DISTINCT x.anc, x.node FROM dropped x
      WHERE x.kind = 5
        AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
        AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3)) d
    WHERE s.node = d.node AND s.key = d.anc;   -- step 101: by (key, node), not one term at a time
  DELETE FROM public.search_pending p USING (SELECT DISTINCT node, anc FROM dropped WHERE kind = 5) x
   WHERE p.key = x.anc AND p.node = x.node
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = x.node AND c.kind = 5 AND c.anc = x.anc)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.src = x.anc AND a.dst = x.node AND a.kind BETWEEN 2 AND 3);
  RETURN NULL;
END$$;
