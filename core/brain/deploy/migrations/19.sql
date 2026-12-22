-- deploy/migrations/19.sql · step 18 -> 19 (core/sql/29-changes.sql): schema step 19: core_stream_changes, which nodes changed in the
-- stream's newly closed window, asked by each brain-api process every 0.25 s (core/api/listen.py).
-- Additive: a new function only, nothing on the write path; code of step 18 runs on it unchanged.
-- from_sql: 929a9dc36ba952d3
-- compat_min: 18
SET ROLE core_owner;

CREATE FUNCTION core_stream_changes(lo numeric, lim int) RETURNS TABLE (hi numeric, nodes uuid[], whole boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric AS h, greatest(least(coalesce(lim, 1000), 1000), 1) AS n),
       c AS (SELECT DISTINCT f.node FROM public.fact f, m
              WHERE lo IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < m.h::text::xid8 LIMIT (SELECT n + 1 FROM m))
  SELECT m.h, (SELECT array_agg(c.node) FROM c), (SELECT count(*) FROM c) > m.n FROM m
$$;
REVOKE ALL ON FUNCTION core_stream_changes(numeric, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_stream_changes(numeric, int) TO core_app;
