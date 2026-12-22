-- deploy/migrations/25.sql · step 24 -> 25 (core/sql/35-db-cpu.sql): database CPU at 1,000 people.
-- Writes NO stored row: one function body replaced (core_stream_changes,
-- same signature and answer, grants kept by CREATE OR REPLACE) and one function added (core_may_see_any, core_may_see's rule on many
-- ids in one call). Catalog only; no table, column, index or policy changes. Code of step 19 runs on it unchanged (the new brain-api
-- code needs step 25: it calls core_may_see_any).
-- from_sql: dcacc1abdabfaaab
-- compat_min: 19
SET ROLE core_owner;

-- 1. core_stream_changes: both ends of the window are index keys of fact_tx (core/sql/35-db-cpu.sql § 1 says why).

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
  IF me IS NULL OR ids IS NULL THEN RETURN '{}'::uuid[]; END IF;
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
