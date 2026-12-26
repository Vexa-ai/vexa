-- What         a package goes in when the deployment names the broker, and beside a holder nobody sees
-- Rows         none is written, changed or deleted by the step; two functions are replaced
-- Access       nobody gains or loses a right by the step: both functions only read. WIDER for a release only, which is the operator's: it is no
--              longer refused when the deployment alone names the broker, nor for a person it names with no members, who holds the closed
--              collection already and whom the operator does not see; so what such a release grants, it now grants. The operator can newly tell
--              that such an id is a person. Every other holder not seen is refused in the same words as one that is not there
-- Way back     a new step with core_release_at and core_release_open of step 124; nothing written meanwhile depends on them
-- from_sql: 5984a40ee48d447d
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_release_at(me uuid, k text, grp text) RETURNS uuid LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text := k; m text[];
BEGIN
  IF k IS NULL THEN RETURN NULL; END IF;
  IF grp IS NULL AND k = '@broker' THEN RETURN public.core_rule_connections(); END IF;
  IF grp IS NULL AND k LIKE '@identity:%' THEN
    RETURN public.core_apply_id(me, NULL, 'automation-identity:' || public.core_release_at(me, substr(k, 11), NULL));
  END IF;
  FOR m IN SELECT * FROM public.core_release_names(t) LOOP t := replace(t, m[1], public.core_release_name(me, m)::text); END LOOP;
  IF length(t) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a key is 1 to 200 characters: %', left(t, 80) USING ERRCODE = '22023'; END IF;
  RETURN public.core_apply_id(me, CASE WHEN pg_input_is_valid(grp, 'uuid') THEN grp::uuid ELSE public.core_release_at(me, grp, NULL) END, t);
END$$;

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
