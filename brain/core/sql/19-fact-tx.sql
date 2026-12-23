-- core/sql/19-fact-tx.sql · every fact carries the top-level transaction that wrote it; the stream's window filters on it
-- (20 Nov 2026; replaces 17-stream.sql's scan start t, which lost facts: core/api/README.md § stream).
-- tx = pg_current_xact_id(): the TOP-LEVEL xid, also under a savepoint, so one transaction's facts fall in one window. core_app
-- may insert only (node, body, source) (03-tables.sql), so tx cannot be stated by a caller. The window [lo, hi) = [snapshot xmin
-- at the previous mark, snapshot xmin now): every transaction below hi has finished, so the window is complete; it is read
-- through the index fact_tx, with no start-time bound and no read of other sessions (pg_stat_activity is no longer used).
-- Adding the column fills existing rows with the installing transaction's xid (one rewrite of fact, under a lock, at install).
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

-- (17-stream.sql no longer grants pg_read_all_stats to core_owner on a fresh install, so there is nothing to take back here)
