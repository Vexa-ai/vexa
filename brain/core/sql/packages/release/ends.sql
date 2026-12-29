-- What a release ends: what the last release had and this one has not, and what becomes of the records of others, one stage at a time.
-- core_apply (packages/release/release.sql) asks these.
SET ROLE core_owner;

-- ---- What the last release had, and this one has not
-- Links that end, [{"src", "dst", "kind"}]: a membership its identity had, a right one of its Groups had on one of its Collections (the list
-- `rights`), everyone's sight of a record it made public, and everyone's sight of the replaced release itself (never of the one this release is
-- kept against).
CREATE FUNCTION core_release_dropped(me uuid, pkg text, ver text, release jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  o AS (SELECT i.r, public.core_release_body(me, 'release:' || i.r) AS b FROM i WHERE (i.r IS NOT NULL AND i.r <> pkg || '@' || ver) OR release IS NULL),
  gone AS (
    SELECT public.core_release_at(me, m->>0, NULL) AS src, public.core_release_at(me, m->>1, NULL) AS dst, 1 AS kind
      FROM o, jsonb_array_elements(CASE WHEN jsonb_typeof(o.b->'members') = 'array' THEN o.b->'members' ELSE '[]' END) m
     WHERE NOT coalesce(release->'members' @> jsonb_build_array(m), false)
    UNION ALL SELECT public.core_release_at(me, m->>0, NULL), public.core_release_at(me, m->>1, NULL), CASE m->>2 WHEN 'see' THEN 2 WHEN 'change' THEN 3 END
      FROM o, jsonb_array_elements(CASE WHEN jsonb_typeof(o.b->'rights') = 'array' THEN o.b->'rights' ELSE '[]' END) m
     WHERE NOT coalesce(release->'rights' @> jsonb_build_array(m), false)
    UNION ALL SELECT public.core_place_now(), public.core_release_at(me, p, NULL), 2
      FROM o, jsonb_array_elements_text(CASE WHEN jsonb_typeof(o.b->'public') = 'array' THEN o.b->'public' ELSE '[]' END) p
     WHERE NOT coalesce(release->'public' ? p, false)
    UNION ALL SELECT public.core_place_now(), public.core_release_key(me, 'release:' || o.r), 2 FROM o
     WHERE release IS NOT NULL AND 'release:' || o.r IS DISTINCT FROM release->>'base')
  SELECT coalesce(jsonb_agg(to_jsonb(g) ORDER BY g.kind, g.dst, g.src), '[]') FROM gone g JOIN public.link l ON l.src = g.src AND l.dst = g.dst AND l.kind = g.kind AND l.until IS NULL $$;

-- Whether an automation is kept when its package drops it: its end would end what it owns.
CREATE FUNCTION core_release_kept(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b->>'kind' = 'Automation' AND (EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = 6)
    OR EXISTS (SELECT 1 FROM jsonb_path_query(b, 'lax $.steps[*].action') a WHERE a IN ('"snapshot"', '"put_copies"'))
    OR EXISTS (SELECT 1 FROM jsonb_path_query(b, 'lax $.on_fail[*].action') a WHERE a IN ('"snapshot"', '"put_copies"'))) $$;

-- Whether a release may end a record that lies in its setup and that it does not bring: a release names each record it writes by a key, so one
-- without any was filed there by a person and is left alone; and so is an automation whose end would end what it owns.
CREATE FUNCTION core_release_may_end(n uuid, b jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node_key k WHERE k.node = n)
     AND NOT public.core_release_kept(n, b) $$;

-- Records that end though no setup holds them: [{"id", "key", "says"}]. A contribution of the last release that this one has not; and a copy made by
-- hand, in the worker's own list and nowhere else, of an automation this release brings.
CREATE FUNCTION core_release_retired(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  c AS (SELECT n.id, k AS key, 'retired by release:' || pkg || '@' || ver AS says
          FROM i, jsonb_array_elements_text(coalesce(public.core_release_body(me, 'release:' || i.r)->'contributions', '[]')) k JOIN public.node n ON n.id = public.core_release_key(me, k)
         WHERE k LIKE 'contribution:%' AND public.b2_json(n.body)->>'kind' = 'Contribution' AND public.b2_json(n.body)->>'package' = pkg AND public.core_place_hand(n.by)
        UNION ALL SELECT n.id, NULL, 'replaced by release:' || pkg || '@' || ver || ': a copy in worker:automations'
          FROM public.link l JOIN public.node n ON n.id = l.src
         WHERE l.dst = public.core_release_key(me, 'worker:automations') AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.src = l.src AND o.kind = 5 AND o.dst <> l.dst)
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'name' = public.b2_json(n.body)->>'name')
           AND EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' AND r.body->>'run_as' = public.b2_json(n.body)->>'run_as')
           AND public.b2_json(n.body)->>'kind' = 'Automation' AND NOT public.core_release_kept(n.id, public.b2_json(n.body)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', c.id, 'key', c.key, 'says', c.says) ORDER BY c.id), '[]') FROM c
   WHERE public.core_may_see(c.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = c.id) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c.id) $$;

-- ---- The records of others
-- What becomes of records that are not the package's, one stage at a time: [{"id", "stage", "why": [], "source"}].
--   substrate            it does not fit its kind any more: it stays to be read, and nobody but the caller may change it
--   elaborated           a live record supersedes it
--   marked for deletion  and nothing links to it but what superseded it. Erasing is nobody's here
CREATE FUNCTION core_release_marks(recs public.core_release_record[], fit jsonb, rname text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH s AS (SELECT l.code FROM public.core_link_names() l WHERE l.name = 'Supersedes'),
  -- the records a stage was said of (fact_stage), of the release's types: no kind is read whole
  q AS MATERIALIZED (SELECT h.node AS id, public.core_release_stage(h.node) AS stage, h.kind
                       FROM (SELECT DISTINCT f.node FROM public.fact f WHERE f.body->>'kind' = 'substrate' AND f.source <> 'core') st
                       JOIN public.record_head h ON h.node = st.node
                      WHERE h.kind IN (SELECT r.body->>'name' FROM unnest(recs) r WHERE r.body->>'kind' = 'Type')),
  x AS MATERIALIZED (SELECT q.id, q.stage FROM q WHERE q.stage IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = q.id) AND public.core_may_see(q.id)
                        AND public.core_kind_reaches(public.core_place_now(), q.kind, q.id)),
  m AS (
    SELECT (w->>'id')::uuid AS id, 'substrate' AS stage, (SELECT jsonb_agg(left(y, 300)) FROM jsonb_array_elements_text(w->'why') y) AS why,
           format('install: %s does not fit %s', f->>'kind', rname) AS source FROM jsonb_array_elements(fit) f, jsonb_array_elements(f->'misfits') w
    UNION ALL SELECT x.id, 'elaborated', (SELECT jsonb_agg('superseded by ' || y.src) FROM (SELECT l.src FROM public.link l, s WHERE l.dst = x.id AND l.kind = s.code
                      AND public.core_may_see(l.src) AND public.core_release_stage(l.src) IS NULL ORDER BY l.src LIMIT 5) y), 'install: rebuilt, ' || rname FROM x WHERE x.stage = 'substrate'
    UNION ALL SELECT x.id, 'marked for deletion', '["nothing links to it but what superseded it"]', 'install: unread, ' || rname FROM x
     WHERE x.stage = 'elaborated' AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = x.id AND l.kind >= 100
                                                     AND NOT EXISTS (SELECT 1 FROM public.link y, s WHERE y.dst = x.id AND y.src = l.src AND y.kind = s.code)))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'stage', m.stage, 'why', m.why, 'source', m.source) ORDER BY m.id), '[]') FROM m WHERE m.why IS NOT NULL $$;

-- The releases me keeps past the newest three of each package, none of them in force: each keeps its head (kind, package, version, digest)
-- and its earlier texts that head too -> how many. Only a release record under the very key apply gives it, made by me; any other record,
-- a person's own included, is never touched. Called at the end of core_apply, so it acts on what is applied from then on.
CREATE FUNCTION core_releases_trim(me uuid) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; k int := 0; was text := current_setting('core.caller', true); head text;
BEGIN
  IF me IS NULL THEN RETURN 0; END IF;
  PERFORM set_config('core.caller', me::text, true);
  FOR r IN
    WITH rel AS (
      SELECT n.id, n.rev, b.b, row_number() OVER (PARTITION BY b.b->>'package' ORDER BY (SELECT m.at FROM public.fact m WHERE m.node = n.id AND m.source = 'core'
                                        AND m.body->>'op' = 'node.create') DESC NULLS LAST, h.seq DESC) AS newer
        FROM public.node_key x JOIN public.node n ON n.id = x.node
        JOIN public.core_creator c ON c.node = n.id AND c.holder = me
        JOIN public.record_head h ON h.node = n.id AND h.kind = 'PackageRelease'
        CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) b
       WHERE x.space = me AND x.own AND x.how < 3 AND x.key LIKE 'release:%'
         AND x.key = 'release:' || (b.b->>'package') || '@' || (b.b->>'version')),
    in_force AS (
      SELECT public.core_release_key(me, 'release:' || (public.b2_json(i.body)->>'release')) AS id
        FROM public.node_key y JOIN public.node i ON i.id = y.node
       WHERE y.space = me AND y.own AND y.key LIKE 'installed:%')
    SELECT rel.* FROM rel WHERE rel.newer > 3 AND NOT rel.b ? 'trimmed'
       AND NOT EXISTS (SELECT 1 FROM in_force f WHERE f.id = rel.id)
     ORDER BY rel.id
  LOOP
    head := jsonb_build_object('kind', 'PackageRelease', 'package', r.b->'package', 'version', r.b->'version', 'digest', r.b->'digest', 'trimmed', true)::text;
    INSERT INTO public.core_trimming VALUES (pg_current_xact_id(), r.id);
    UPDATE public.node SET body = head, rev = r.rev + 1 WHERE id = r.id;
    UPDATE public.node_rev SET prev = head WHERE node = r.id AND rev <= r.rev;
    DELETE FROM public.core_trimming WHERE xid = pg_current_xact_id() AND node = r.id;
    k := k + 1;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN k;
END$$;
REVOKE ALL ON FUNCTION core_releases_trim(uuid) FROM PUBLIC;
