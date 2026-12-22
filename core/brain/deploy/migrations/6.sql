-- deploy/migrations/6.sql · step 5 -> 6: core/sql/19-fact-tx.sql, fact.tx (top-level xid) + index fact_tx; the stream's window
-- filters on it (fixes lost events). Same function signatures; code of step 1 on runs on it. Rewrites fact once (a lock).
-- from_sql: 446fc5e878088c3b
-- compat_min: 1
SET ROLE core_owner;

ALTER TABLE fact ADD COLUMN tx xid8 NOT NULL DEFAULT pg_current_xact_id();
CREATE INDEX fact_tx ON fact (tx, id);
DROP INDEX fact_at;

CREATE OR REPLACE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric, now()     -- t is kept in the answer for the callers; unused
$$;

-- the facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL AND public.core_may_see(f.node)
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;

RESET ROLE;
-- only when step 2 granted it (a migrating role that could not grant it then has nothing to take back; spikes/o3-managed-pg)
DO $$ BEGIN
  IF pg_has_role('core_owner', 'pg_read_all_stats', 'MEMBER') THEN REVOKE pg_read_all_stats FROM core_owner; END IF;
END $$;
