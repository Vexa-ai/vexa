-- core/sql/29-changes.sql · which nodes changed in the stream's newly closed window, for the change listener (24 Nov 2026:
-- no trigger; each server checks for changes 4 times a second).
-- Each brain-api process asks this once every 0.25 s (core/api/listen.py) and wakes the waiting GET /v1/stream requests on the
-- nodes it names; a woken request reads core_stream(...) as its own caller, so the access check per event is unchanged.
-- Nothing on the write path: no trigger, no notification, no lock at commit (a NOTIFY serialises every commit).
-- The window is exactly the stream's own (17-stream.sql, 19-fact-tx.sql): [lo, hi) of top-level transaction ids, hi = the
-- snapshot's xmin now, so every transaction below hi has ended and the window is complete. lo NULL: no window yet, only hi.
-- Answers node ids only (no body, no source, no writer), at most lim (1..1000) of them; whole = true when more nodes changed than
-- that, and the caller then treats the window as "every node". It runs with no caller: core_app (brain-api's own login) learns
-- which node ids changed and nothing else, as it already holds every row behind the walls.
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
