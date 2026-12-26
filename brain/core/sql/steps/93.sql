-- deploy/migrations/93.sql . step 92 -> 93 (core/sql/22-queue-open.sql, 47-find.sql, 17 Dec 2026), **NODATA**: speed only.
-- Measured (step 91's per-trigger timing, 98 link inserts in one batch): link_queue_open_i ~96 ms and link_search_i
-- ~90 ms per link; everything else under 5 ms.
-- (1) queue_open_link calls core_item_done(src), whose EXISTS over fact (node, source 'queue', op 'done') had no index that matched
--     and read every fact of the node. A partial index on exactly that predicate: one probe.
-- (2) search_grant (same signature, settings, grants; DELETE path, advisory lock and FOR SHARE as they were): on INSERT, a pair
--     (key, node) whose '#all' entry is there already has every term of the body (see the function), so it returns at once; and
--     the INSERT names one arbiter, (key, term, node), instead of every unique index. The same entries either way.
-- One index added, one function re-bodied; no table, column or constraint touched; nothing stored is written or deleted. Code of step
-- 56 on runs on it unchanged.
-- Undo: DROP INDEX fact_queue_done; search_grant as core/sql/47-find.sql had it at step 92.
-- from_sql: 30462c19c4d527f2
-- compat_min: 56
SET ROLE core_owner;

CREATE INDEX fact_queue_done ON public.fact (node) WHERE source = 'queue' AND (body->>'op') = 'done';

CREATE OR REPLACE FUNCTION search_grant() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; q bigint; s uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.src ELSE OLD.src END; d uuid := CASE WHEN TG_OP = 'INSERT' THEN NEW.dst ELSE OLD.dst END;
BEGIN
  PERFORM pg_advisory_xact_lock(20261122, (hashtext(s::text || ':' || d::text) & 255));   -- 256 buckets: bounded locks (25)
  IF TG_OP = 'INSERT' THEN
    SELECT body, seq INTO b, q FROM public.node WHERE id = d FOR SHARE;
    -- step 93 (speed): the pair is already indexed when its '#all' entry is there. Every writer that adds '#all' (this one, search_in_add,
    -- the fill, the repair) adds all of the body's terms in the same statement, search_body keeps them current under every key, and the
    -- removals take all of them; so '#all' present means every term is present, and the INSERT below would add nothing.
    IF EXISTS (SELECT 1 FROM public.search_idx x WHERE x.key = s AND x.term = '#all' AND x.node = d) THEN RETURN NULL; END IF;
    -- one arbiter: an entry is named by (key, term, node); seq is its node's, one value of core_seq per node, so (key, term, seq)
    -- names only this node's entries
    INSERT INTO public.search_idx (key, term, seq, node) SELECT s, t, q, d FROM unnest(public.core_index_terms(b)) t
      ON CONFLICT (key, term, node) DO NOTHING;
  ELSE
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = s AND a.dst = d AND a.kind BETWEEN 2 AND 3)
       OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = d AND c.kind = 5 AND c.anc = s) THEN RETURN NULL; END IF;
    SELECT body INTO b FROM public.node WHERE id = d FOR SHARE;
    DELETE FROM public.search_idx WHERE key = s AND term = ANY (public.core_index_terms(b)) AND node = d;
  END IF;
  RETURN NULL;
END$$;
