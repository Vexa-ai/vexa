-- deploy/migrations/29.sql · step 28 -> 29 (core/sql/40-last-facts.sql): core_last_facts(ids, kinds, scan), each end's last fact for the node
-- read with the fact wall judged once per end, not once per scanned fact: the rows LAST_FACTS answered before.
-- Writes NO stored row: one function added. Catalog only; no table, column, index or policy is touched. Code of step 19 runs on it
-- unchanged (brain-api uses the function once it exists, LAST_FACTS before).
-- from_sql: b31835d39c1badc0
-- compat_min: 19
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
