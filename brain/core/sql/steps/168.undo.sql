-- The way back of step 168: the two readers as step 167 left them. Nothing else was changed by 165.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_apply_in_events(x uuid) RETURNS TABLE (op text, dst uuid, writer uuid, caused boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT h.body->>'op', (SELECT g.node FROM public.fact g WHERE g.tx = h.tx AND g.source = 'core' AND g.body->>'lid' = h.body->>'lid'
                                                          AND g.body->>'side' = 'dst' LIMIT 1), h.by, h.body ? 'cause'
    FROM public.fact h WHERE h.node = x AND h.source = 'core' AND h.body ? 'lid' AND h.body->>'side' = 'src' AND h.body->>'kind' = '5'
$$;

CREATE OR REPLACE FUNCTION core_release_open(me uuid, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH a AS (SELECT r.*, public.core_may_see(r.id) AS seen FROM unnest(recs) r WHERE r.closed IS NOT NULL AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.id)),
       c AS (SELECT * FROM a WHERE seen),
       g AS (SELECT c.id, c.sent, k.key, k.value, public.core_may_see(k.key::uuid) AS seen FROM c, jsonb_each(c.closed) k WHERE pg_input_is_valid(k.key, 'uuid'))
  SELECT 'closed', a.sent, format('%s is closed, and is not there or not yours to see', a.sent) FROM a WHERE NOT a.seen
  UNION ALL SELECT 'closed', g.sent, format('%s is closed, and its holder %s is not there or not yours to see', g.sent, g.key) FROM g WHERE NOT g.seen
     AND NOT (g.value = '[]' AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = g.key::uuid AND l.dst = g.id AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()))
              AND EXISTS (SELECT 1 FROM public.node p WHERE p.id = g.key::uuid AND public.b2_json(p.body)->>'kind' = 'Person'))
  UNION ALL SELECT 'closed', c.sent, format('%s is closed, and %s could read it', c.sent, l.src) FROM c JOIN public.link l ON l.dst = c.id AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
   WHERE l.src <> me AND NOT c.closed ? l.src::text AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(c.grants) g WHERE g->>'kind' = '3' AND g->>'holder' = l.src::text)
  UNION ALL SELECT 'closed', c.sent, format('%s is closed, and is filed in %s, whose holders would read it', c.sent, l.dst) FROM c JOIN public.link l ON l.src = c.id AND l.kind = 5
  UNION ALL SELECT 'closed', g.sent, format('%s is closed, and its holder %s has a member it does not name', g.sent, g.key) FROM g
   WHERE g.seen AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = g.key::uuid AND l.dst = g.id AND l.kind IN (2, 3))
     AND (SELECT count(*) > jsonb_array_length(g.value) OR coalesce(bool_or(NOT g.value ? f.by::text), false) FROM public.fact f
           WHERE f.node = g.key::uuid AND f.source = 'core' AND f.body->>'op' = 'link.add' AND f.body->>'kind' = '1' AND f.body->>'side' = 'dst')
$$;
