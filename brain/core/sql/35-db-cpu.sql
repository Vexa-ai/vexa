-- core/sql/35-db-cpu.sql · database CPU at 1,000 people (25 Nov 2026; load test:
-- Postgres 2.8 of 4 cores, the listener's poll ~25% of it). Catalog only: no stored row is written.
--
-- 1. core_stream_changes (29-changes.sql), same signature, same answer. The old body compared f.tx with the window's top through a
--    join to the CTE m, so the top was no index key: as a SQL function the body is optimised with lo unknown, Postgres saw only
--    "tx >= lo" (a third of the table) and walked fact_pkey over EVERY fact, filtering tx (auto_explain on the 25 Nov stand: Rows
--    Removed by Filter 18,923 to return 60; 18.4 ms a call at 1,000 people, growing with the fact table, times 4 a second per API
--    process). Now both ends of the window are index keys of fact_tx (the top is a scalar subquery, so a parameter of the scan),
--    and the scan sits under OFFSET 0 so it stays a range scan of fact_tx: the cost is the window's own facts, whatever the table's
--    size. The window is the same [lo, hi), hi the same snapshot xmin; the node ids, the limit and `whole` are the same.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_stream_changes(lo numeric, lim int) RETURNS TABLE (hi numeric, nodes uuid[], whole boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS MATERIALIZED (SELECT pg_snapshot_xmin(pg_current_snapshot()) AS x, greatest(least(coalesce(lim, 1000), 1000), 1) AS n),
       c AS (SELECT DISTINCT w.node FROM (SELECT f.node FROM public.fact f                   -- pin: OFFSET 0 keeps the range scan alone
                                           WHERE lo IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < (SELECT m.x FROM m) OFFSET 0) w
              LIMIT (SELECT m.n + 1 FROM m))
  SELECT m.x::text::numeric, (SELECT array_agg(c.node) FROM c), (SELECT count(*) FROM c) > m.n FROM m
$$;

-- 2. core_may_see_any(ids): the ids among these the caller may see, each by exactly core_may_see's rule (05-access.sql), in one call.
--    core_may_see answers one node per call and works out the caller's side (the caller, its groups, "all") again on every call;
--    a node read with ends asks it once per link and once per end (14.5 M calls, ~17% of the database's time at 1,000 people).
--    Here the caller's side is worked out once, then each id gets core_may_see's own test: a live `see` or `change` link from that
--    side to the node or to a collection the node is in (closure kind 5). Within one statement this is the same answer as calling
--    core_may_see on each id: a STABLE function reads the calling statement's snapshot, and now() is the transaction's.
--    The same two pins as core_may_see (COALESCE(a.src, a.src), a.kind BETWEEN 2 AND 3). With no caller set, or NULL: no ids.
--    NULL elements and repeats are dropped; the order of the answer is not meaningful. It returns only ids it was given.
CREATE FUNCTION core_may_see_any(ids uuid[]) RETURNS uuid[] LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[];
BEGIN
  IF me IS NULL OR ids IS NULL OR public.core_caller_ended() THEN RETURN '{}'::uuid[]; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN ARRAY(SELECT DISTINCT u.x FROM unnest(ids) u(x) WHERE u.x IS NOT NULL AND EXISTS (SELECT 1 FROM public.link a
    WHERE a.dst = ANY (ARRAY[u.x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = u.x AND c.kind = 5))
      AND a.kind BETWEEN 2 AND 3
      AND COALESCE(a.src, a.src) = ANY (g)
      AND (a.until IS NULL OR a.until > now())));
END$$;
REVOKE ALL ON FUNCTION core_may_see_any(uuid[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_may_see_any(uuid[]) TO core_app;
