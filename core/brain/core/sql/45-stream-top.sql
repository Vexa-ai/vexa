-- core/sql/45-stream-top.sql · a window's top sized by what is in it (C11): from lo, the top with about lim facts below it, never past
-- the stream's top now. A reader catching up reads a backlog in windows of about lim facts each, through fact_tx (19-fact-tx.sql).
-- Answers a position only, never a fact.
SET ROLE core_owner;
CREATE FUNCTION core_stream_top(lo numeric, lim int) RETURNS TABLE (h numeric, t timestamptz, more boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric AS h),
       s AS (SELECT least(m.h, coalesce((SELECT f.tx::text::numeric + 1 FROM public.fact f
                                          WHERE f.tx >= lo::text::xid8 AND f.tx < m.h::text::xid8
                                          ORDER BY f.tx OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1), m.h)) AS h, m.h AS now_h FROM m)
  SELECT s.h, now(), s.h < s.now_h FROM s
$$;
REVOKE ALL ON FUNCTION core_stream_top(numeric, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_stream_top(numeric, int) TO core_app;
