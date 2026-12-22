-- core/sql/90-search-drop.sql . search-drop (17 Dec 2026, speed): a key's entries of a node go by (key, node), not term by term.
-- When a see or change link or an `in` pair goes and the key no longer reaches the node, search_grant and search_in_drop
-- (88-search-queue.sql) split the node's whole body into its terms (core_index_terms) and deleted one entry per term. That is per
-- removed row (a FOR EACH ROW trigger for links), so a release that unlinks many links from one record split the same body each
-- time: on the stand (search_idx 11 M rows) 52 ms per removed key for a 20 000-word body, 3.9 ms for a 300-word one. Now the entries of
-- that key and node are deleted through search_idx_node (node): 18 ms and 0.6 ms. Same guards, same pair locks, and the node is
-- still locked FOR SHARE first (a body edit waits, as before). It also removes any entry of that key and node whose term the body
-- no longer has: fewer entries under a key that lost the node, never more.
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
