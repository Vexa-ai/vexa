-- core/sql/31-run-visible.sql · schema step 21: an automation's run record is readable by whoever may see the automation
-- (R1, 24 Nov 2026; sealed automation.v1: the last run is a fact on the Automation, visible to its scope).
--   The provenance rule (26-provenance.sql, R7) shows reserved-source facts (worker, queue, sign, erase, ...) only to holders of
--   change. One kind is let through to holders of see: source worker AND body.kind run. Only the core writes such a fact
--   (core_worker_record: the operator, source worker, R4 reserved), so widening its read lets nobody write or fake one. Every
--   other fact keeps exactly the rule it had: the old policy is kept whole as the ELSE branch.
SET ROLE core_owner;

DO $$
DECLARE q text;
BEGIN
  SELECT qual INTO q FROM pg_policies WHERE schemaname = 'public' AND tablename = 'fact' AND policyname = 'fact_see';
  EXECUTE 'DROP POLICY fact_see ON fact';
  EXECUTE 'CREATE POLICY fact_see ON fact FOR SELECT USING (CASE WHEN fact.source = ''worker'' AND (fact.body->>''kind'') = ''run'''
       || ' THEN public.core_may_see(fact.node) ELSE (' || q || ') END)';
END$$;
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f
   WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL
     AND CASE WHEN f.source = 'worker' AND (f.body->>'kind') = 'run' THEN public.core_may_see(f.node)
              WHEN f.source = 'core' OR left(f.source, 5) = 'core:' OR f.source = 'consent'
                   OR f.source IN (SELECT r.source FROM public.core_reserved_source r) THEN public.core_may_change(f.node)
              ELSE public.core_may_see(f.node) END
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;
