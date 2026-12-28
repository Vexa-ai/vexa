-- The answer of core_apply (packages/release/apply.sql), made from the plans: who gains or loses access, and what changes, key by key.
SET ROLE core_owner;

-- ---- The answer, from the plans
-- Whose access moves. Not said, because every package brings them and they say nothing about anybody's records: that everyone sees and the operators
-- change each setup, kind, type, tool, release and Installed record that is new; and that the caller may change what it makes.
CREATE FUNCTION core_release_access(me uuid, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH i AS MATERIALIZED (SELECT e FROM jsonb_array_elements((p->'plan') || (p->'beside')) e),
  plain AS MATERIALIZED (SELECT (e->>'id')::uuid AS id FROM i WHERE e->>'state' = 'create' AND e->>'kind' IN ('Setup', 'Kind', 'Type', 'Tool', 'Installed', 'PackageRelease')),
  adds AS (SELECT public.core_release_adds((p->'plan') || (p->'beside')) || (p->'again')
               || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.space, 'dst', r.id, 'kind', 3)) FROM unnest(recs) r JOIN i ON i.e->>'id' = r.id::text WHERE r.space IS NOT NULL AND i.e->>'state' = 'create'), '[]') AS l),
  m AS (SELECT * FROM adds, public.core_access_moves(adds.l, (p->'moved') || (p->'dropped') || (p->'taken')))
  SELECT coalesce(jsonb_agg(jsonb_build_object('who', m.who, 'record', m.record, 'may', x.may, 'moves', x.moves) ORDER BY m.record, m.who, x.may), '[]')
    FROM m CROSS JOIN LATERAL (SELECT array_position(ARRAY['nothing', 'member', 'see', 'change'], m.was) AS w, array_position(ARRAY['nothing', 'member', 'see', 'change'], m.now) AS n) k
    CROSS JOIN LATERAL (SELECT CASE WHEN k.n > k.w THEN m.now ELSE m.was END AS may, CASE WHEN k.n > k.w THEN 'gains' ELSE 'loses' END AS moves) x
   WHERE m.who <> me AND NOT (m.record IN (SELECT plain.id FROM plain) AND ((m.who = public.core_place_now() AND m.now = 'see') OR (m.who = public.core_operator_group() AND m.now = 'change'))) $$;

CREATE FUNCTION core_release_uncounted(fit jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(f - 'records' ORDER BY o), '[]') FROM jsonb_array_elements(fit) WITH ORDINALITY x(f, o) $$;
-- What changes, by key. A version whose setup stood here already and is not in force comes into force with everything that is filed in it, though
-- not a letter of it changes: the landing takes every record filed there, whoever filed it and ended ones too. So each is said, those of the
-- release as each is said of a version whose filings are new, and the others by the key they have in the caller's names, else by their id; of
-- those the caller may not see, only how many there are.
CREATE FUNCTION core_release_changes(pkg text, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH waits AS MATERIALIZED (SELECT DISTINCT l.src AS id FROM public.link l WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean
                  AND EXISTS (SELECT 1 FROM jsonb_array_elements(p->'plan') s WHERE s->>'id' = p->>'setup' AND s->>'state' <> 'create')),
  others AS MATERIALIZED (SELECT w.id, public.core_may_see(w.id) AS seen FROM waits w WHERE NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = w.id))
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'key', z.key, 'change', z.change) ORDER BY z.o, z.n, z.key), '[]') FROM (
    SELECT r.sent AS key, CASE WHEN e->>'state' = 'create' OR (e->>'unend')::boolean THEN 'new' ELSE 'changed' END AS change, 0 AS o, r.o AS n
      FROM jsonb_array_elements((p->'plan') || (p->'beside')) e JOIN unnest(recs) r ON r.id::text = e->>'id'
     WHERE e->>'state' <> 'same' OR (e->>'unend')::boolean OR e->'links' <> '[]' OR e->'grants' <> '[]'
        OR r.id IN (SELECT w.id FROM waits w) OR (e->>'id' = p->>'setup' AND (p->>'landing')::boolean)
    UNION ALL SELECT coalesce((SELECT m.key FROM (SELECT public.core_pkg_made_key(x.id)->>'key' AS key) m
                                  WHERE public.core_release_key(public.core_caller(), m.key) = x.id AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.sent = m.key)), x.id::text),
                     'changed', 1, 0 FROM others x WHERE x.seen
    UNION ALL SELECT 'records filed in it that you may not see: ' || count(*), 'changed', 2, 0 FROM others x WHERE NOT x.seen HAVING count(*) > 0
    UNION ALL SELECT coalesce(e->>'key', e->>'id'), 'gone', 3, n FROM jsonb_array_elements(p->'ended') WITH ORDINALITY x(e, n)) z $$;
