-- deploy/migrations/21.sql · step 20 -> 21 (core/sql/31-run-visible.sql): a worker run record (source worker, kind run) is readable by
-- whoever may see its automation. The fact_see policy keeps its old rule whole as the ELSE
-- branch; core_stream gains the same one case. Additive read widening (compat_min 19).
-- from_sql: 362e946cb2ba04d2
-- compat_min: 19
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
