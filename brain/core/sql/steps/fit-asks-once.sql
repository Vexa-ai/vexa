-- What         an install asks once, not twice, whether the records people have fit a kind it is about to put in force
-- Rows         none is written, changed or deleted by the step; one function is replaced
-- Access       nobody gains or loses a right, and nobody sees more or less: the function has the owner, the grants and the settings it had, reads
--              the same records behind the same check, and answers what it answered
-- Way back     a new step with core_release_fit of step 120; nothing written meanwhile depends on it
-- from_sql: bb40d21c6dd45d9a
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_release_fit(recs public.core_release_record[]) RETURNS TABLE (kind text, records bigint, misfits jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH d AS MATERIALIZED (
    SELECT r.body->>'name' AS kind, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Type'))->0 AS t, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Kind'))->0 AS k,
           (array_agg(r.once IS NOT TRUE) FILTER (WHERE r.body->>'kind' = 'Kind'))[1] AND NOT EXISTS (SELECT 1 FROM public.landed l
              WHERE l.setup = (SELECT s.id FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' LIMIT 1) AND l.scope = '00000000-0000-0000-0000-000000000001') AS shown
      FROM unnest(recs) r WHERE r.body->>'name' IS NOT NULL AND ((r.body->>'kind' = 'Type' AND r.body->'strict' = 'true') OR (r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2'))
     GROUP BY 1),
  mine AS MATERIALIZED (SELECT r.id FROM unnest(recs) r),
  x AS MATERIALIZED (SELECT d.kind, d.t, CASE WHEN d.shown THEN NULL ELSE d.k END AS k, n.id, n.body FROM d CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = d.kind OFFSET 0) h JOIN public.node n ON n.id = h.node
                      WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AND n.id NOT IN (SELECT mine.id FROM mine)
                        AND public.core_may_see(n.id) AND public.core_release_stage(n.id) IS NULL OFFSET 0),
  m AS MATERIALIZED (SELECT x.kind, x.id, CASE WHEN x.t IS NOT NULL OR x.k IS NOT NULL THEN public.core_release_misses(public.b2_json(x.body), x.t, x.k) END AS why FROM x)
  SELECT d.kind, count(m.id), coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'why', to_jsonb(m.why[1:5])) ORDER BY m.id) FILTER (WHERE cardinality(m.why) > 0), '[]')
    FROM d LEFT JOIN m ON m.kind = d.kind GROUP BY d.kind $$;

