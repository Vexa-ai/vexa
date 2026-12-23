-- core/sql/40-last-facts.sql · schema step 29: core_last_facts(ids, kinds, scan), the node read's `last_fact` of each end in one call,
-- with the fact wall judged once per end instead of once per fact (27 Nov 2026: a reader opening one node read
-- GET /v1/node/<id> with 500 linked nodes and 14 last_fact_kinds 22 times, 2.8 s on average, 2.3 s alone, on a live deployment).
-- Why: the read's LAST_FACTS ran as core_app, so the fact table's row policy (fact_see: 08-walls, 26-provenance, 31-run-visible,
-- 34-confirm) judged EVERY one of each end's up to `scan` newest facts with core_may_change / the see wall, before the kind filter
-- kept one: 110 linked nodes x ~73 facts = 8,000 policy checks, 81,239 buffers, 228 ms on the stand (Postgres 17, 51k nodes, 3.6M facts),
-- and up to 500 x 200 = 100,000 checks per read.
-- What it answers: exactly what LAST_FACTS answered as core_app: for each id the caller may see (core_may_see_any: the walls' see
-- check, which is fact_see's last case), the newest fact whose body.kind is one of kinds among that node's `scan` newest facts the
-- caller may see under fact_see; nodes with none are not listed. fact_see per fact, with the node's two answers worked out once:
--   source 'confirm'                                        -> may change the node
--   source 'worker' with body.kind 'run'                    -> may see the node
--   source 'core', 'core:...', 'consent' or a reserved one  -> may change the node
--   any other                                               -> may see the node
-- So on a node the caller may see: every fact when it may also change the node, else every fact but the change-only ones.
-- How: per id one core_may_change (in a MATERIALIZED CTE: inlined, Postgres re-ran it for every fact), then the node's newest facts from fact_pkey (node, id) with that filter, `scan` of them, then
-- the kind. Nothing with no caller. Catalog only; no stored row. JIT off (as 38, 39).
SET ROLE core_owner;

CREATE FUNCTION core_last_facts(ids uuid[], kinds text[], scan int)
RETURNS TABLE (node uuid, id bigint, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR kinds IS NULL OR scan IS NULL OR scan < 1 THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT u.x AS id, public.core_may_change(u.x) AS chg FROM unnest(public.core_may_see_any(ids)) AS u(x))
    SELECT v.id, lf.id, lf.body, lf.source, lf.by, lf.at
      FROM v CROSS JOIN LATERAL (
        SELECT f.id, f.body, f.source, f.by, f.at
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact f
                 WHERE f.node = v.id
                   AND (v.chg OR NOT (f.source = 'confirm'
                        OR (NOT (f.source = 'worker' AND (f.body->>'kind') = 'run')
                            AND (f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent' OR f.source = ANY (res)))))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf;
END$$;
REVOKE ALL ON FUNCTION core_last_facts(uuid[], text[], int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_last_facts(uuid[], text[], int) TO core_app;
