-- One release: all it would do, read before anything is written (core_release_plan), and the writing of it (core_release_do).
-- core_apply (packages/release/release.sql) calls these for each release it is given.
SET ROLE core_owner;

-- {plan, beside, dropped, ended, marks, fit, base, landing, ways, held}: all that one release would do, read before any of it is written. ways: why the
-- database could not even compare it; held: the records of others that cannot be marked, for the right their maker has or gave is the maker's to end;
-- passed: the records of others an erase left that nobody may change (erase/erase.sql): they are said, not marked, and hold nothing.
CREATE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE st public.core_release_record; own public.core_release_record[]; rel jsonb; rname text; d jsonb := '{}'; f jsonb; ended jsonb := '[]'; moved jsonb := '[]'; marks jsonb; passed jsonb; again jsonb := '[]'; bad jsonb; leaving jsonb := '[]';
        place CONSTANT uuid := public.core_place_now();
BEGIN
  SELECT r.* INTO st FROM unnest(recs) r WHERE r.body->>'kind' = 'Setup';
  SELECT r.body INTO rel FROM unnest(recs) r WHERE r.body->>'kind' = 'PackageRelease';
  rname := pkg || '@' || ver;
  own := public.core_release_own(recs);
  IF st.id IS NOT NULL THEN
    d := public.core_apply_diff(st.body->>'name', (SELECT jsonb_agg(jsonb_build_object('key', r.key, 'id', r.id, 'space', r.space, 'body', r.body, 'links', r.links, 'grants', r.grants) ORDER BY i)
                                          FROM unnest(own) WITH ORDINALITY r(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i)));
    IF jsonb_array_length(d->'conflicts') > 0 THEN
      SELECT jsonb_agg(jsonb_build_object('package', pkg, 'what', 'taken', 'name', coalesce(k.sent, c->>'key', c->>'id', st.sent), 'why',
               (c->>'why') || coalesce(': ' || CASE jsonb_typeof(c->'holder') WHEN 'array' THEN (SELECT string_agg(h, ', ') FROM jsonb_array_elements_text(c->'holder') h) ELSE c->>'holder' END, '')) ORDER BY x.o)
        INTO bad FROM jsonb_array_elements(d->'conflicts') WITH ORDINALITY x(c, o) LEFT JOIN unnest(own) k ON k.id::text = c->>'id';
      RETURN jsonb_build_object('ways', bad);
    END IF;
    IF rel IS NOT NULL THEN
      -- an automation is in one setup only: the worker runs what a setup in force holds
      SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 5) ORDER BY l.src), '[]') INTO moved FROM unnest(own) r JOIN public.link l ON l.src = r.id AND l.kind = 5
       WHERE r.body->>'kind' = 'Automation' AND (d->>'landing')::boolean AND l.dst::text = d#>>'{base,setup}';
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e->>'id', 'key', e->>'key',
             'says', CASE WHEN rel IS NOT NULL AND e->>'kind' IN ('Automation', 'Contribution') THEN 'retired by release:' || rname END)) ORDER BY o), '[]') INTO ended
      FROM jsonb_array_elements(d->'retire') WITH ORDINALITY x(e, o) JOIN public.node n ON n.id = (e->>'id')::uuid
     WHERE rel IS NULL OR public.core_release_may_end(n.id, public.b2_json(n.body));
  END IF;
  IF rel IS NOT NULL THEN
    ended := ended || coalesce((SELECT jsonb_agg(e) FROM jsonb_array_elements(public.core_release_retired(me, pkg, ver, recs)) e
                                 WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(ended) x WHERE x->>'id' = e->>'id')), '[]');
    -- everyone sees again what the release in force is kept against
    SELECT coalesce(jsonb_agg(jsonb_build_object('src', place, 'dst', n.id, 'kind', 2)), '[]') INTO again FROM public.node n
     WHERE n.id = public.core_release_key(me, rel->>'base') AND rel->>'base' LIKE 'release:%'
       AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = place AND l.dst = n.id AND l.kind = 2 AND l.until IS NULL);
  END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(x)), '[]') INTO f FROM public.core_release_fit(recs) x;
  marks := public.core_release_marks(recs, f, rname);
  SELECT coalesce(jsonb_agg(m || '{"stage": "passed by", "why": ["nobody may change it since an erase"]}'::jsonb) FILTER (WHERE public.core_erase_locked((m->>'id')::uuid)), '[]'),
         coalesce(jsonb_agg(m) FILTER (WHERE NOT public.core_erase_locked((m->>'id')::uuid)), '[]')
    INTO passed, marks FROM jsonb_array_elements(marks) m;
  leaving := public.core_apply_leaving(d, ended);
  RETURN jsonb_build_object('ways', '[]'::jsonb, 'plan', coalesce(d->'items', '[]'), 'base', d->'base', 'landing', coalesce(d->'landing', 'false'), 'setup', d->'setup', 'ended', ended, 'moved', moved,
    'beside', public.core_release_beside(public.core_release_rest(recs)), 'dropped', CASE WHEN rel IS NULL THEN '[]' ELSE public.core_release_dropped(me, pkg, ver, rel) END || public.core_release_ungiven(pkg, recs), 'again', again, 'fit', f, 'marks', marks, 'passed', passed,
    'held', (SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'what', 'misfits', 'name', m->>'id', 'why', format('%s does not fit (%s), and only who made it may take back the rights on it', m->>'id', m#>>'{why,0}')) ORDER BY m->>'id'), '[]')
               FROM jsonb_array_elements(marks) m WHERE NOT public.core_may_change((m->>'id')::uuid) OR (m->>'stage' = 'substrate' AND EXISTS (
                 SELECT 1 FROM public.link l JOIN public.core_creator c ON c.node = l.dst AND c.holder <> me WHERE l.dst = (m->>'id')::uuid AND l.kind = 3 AND l.src <> me AND c.holder IN (l.src, l.by)))),
    'taken', (SELECT coalesce(jsonb_agg(jsonb_build_object('src', l.src, 'dst', l.dst, 'kind', 3) ORDER BY l.dst, l.src), '[]') FROM jsonb_array_elements(marks) m JOIN public.link l ON l.dst = (m->>'id')::uuid AND l.kind = 3
                WHERE m->>'stage' = 'substrate' AND l.src <> me))
    || CASE WHEN (d->>'land_again')::boolean THEN '{"land_again": true}'::jsonb ELSE '{}' END
    || CASE WHEN leaving <> '[]' THEN jsonb_build_object('leaving', leaving) ELSE '{}' END;
END$$;

-- The setup and the records it lists, the setup first; and the rest: what the brain keeps of the release itself, or all when there is no setup.
CREATE FUNCTION core_release_own(recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(r ORDER BY (r.body->>'kind' = 'Setup') DESC, r.o), '{}') FROM unnest(recs) r
   WHERE EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup') AND r.body->>'kind' IS DISTINCT FROM 'Installed' AND r.body->>'kind' IS DISTINCT FROM 'PackageRelease' $$;
CREATE FUNCTION core_release_rest(recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(array_agg(r ORDER BY r.o), '{}') FROM unnest(recs) r
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup') $$;

-- What a package that ends takes with it: its records that may end, then its setup, then the record that says it is in force. The release stays, as history, and
-- so does all that people wrote. The same shape as core_release_plan.
CREATE FUNCTION core_release_leaves_with(me uuid, pkg text, ver text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH l AS (SELECT ld.*, n.by AS writer, n.at AS written, public.b2_json(n.body) AS b FROM public.landed ld JOIN public.node n ON n.id = ld.setup
              WHERE ld.scope = public.core_place_now() AND ld.name = pkg AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)),
  o AS (SELECT f.src AS id, 1 AS o FROM l JOIN public.link f ON f.dst = l.setup AND f.kind = 5
        UNION SELECT public.core_key_id_of(l.by, k), 1 FROM l, unnest(public.core_apply_owns(l.b)) k WHERE l.written <= l.at AND public.core_place_hand(l.writer)
        UNION SELECT l.setup, 2 FROM l
        UNION SELECT n.id, 3 FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg)) AND public.b2_json(n.body)->>'kind' = 'Installed'),
  e AS (SELECT o.*, public.b2_json(n.body)->>'kind' AS kind, public.core_pkg_made_key(n.id)->>'key' AS key
          FROM o JOIN public.node n ON n.id = o.id WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)
           AND (o.o > 1 OR public.core_release_may_end(n.id, public.b2_json(n.body)))
           -- another package holds it too: it stays
           AND NOT EXISTS (SELECT 1 FROM public.link x JOIN public.landed y ON y.setup = x.dst AND y.scope = public.core_place_now() WHERE x.src = o.id AND x.kind = 5 AND y.name <> pkg))
  SELECT jsonb_build_object('ways', '[]'::jsonb, 'plan', '[]'::jsonb, 'base', (SELECT jsonb_build_object('setup', l.setup, 'version', l.version) FROM l), 'landing', false, 'moved', '[]'::jsonb,
    'ended', coalesce((SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e.id, 'key', e.key, 'says', CASE WHEN e.kind IN ('Automation', 'Contribution') THEN 'retired with ' || pkg || ' ' || ver END))
                                        ORDER BY e.o, e.id) FROM e), '[]'),
    'beside', '[]'::jsonb, 'dropped', public.core_release_dropped(me, pkg, ver, NULL) || public.core_release_ungiven(pkg, '{}'), 'again', '[]'::jsonb, 'fit', '[]'::jsonb, 'marks', '[]'::jsonb, 'taken', '[]'::jsonb) $$;

-- The plan of one release, written.
CREATE FUNCTION core_release_do(me uuid, pkg text, ver text, recs public.core_release_record[], p jsonb, source jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE rname text := pkg || '@' || ver; e jsonb; r record; inst uuid; s0 bigint := nextval('public.core_seq');   -- links after it are this write's
BEGIN
  -- a field the package still owns in a record that people edit: said on the record, for its readers
  FOR r IN SELECT x.id, x.body FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) i ON i->>'id' = x.id::text WHERE x.once AND i->>'state' = 'edit' LOOP
    PERFORM public.core_release_say(r.id, jsonb_strip_nulls(jsonb_build_object('kind', 'changed', 'what', 'The package updated the default', 'why', rname, 'where', pkg,
      'version', CASE WHEN r.body->>'version' ~ '^v[0-9]+$' THEN r.body->'version' END)), 'install: ' || rname);
  END LOOP;
  PERFORM public.core_release_write(public.core_release_own(recs), p->'plan');
  PERFORM public.core_release_unlink(p->'moved');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'ended') x LOOP
    IF e ? 'says' THEN
      PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'retired', 'release', 'release:' || rname, 'says', e->>'says'), 'install:' || rname);
    END IF;
    PERFORM public.core_end((e->>'id')::uuid, 'retired');
  END LOOP;
  IF p ? 'leaving' THEN PERFORM public.core_apply_let_go((p->>'setup')::uuid, p->'leaving'); END IF;
  IF (p->>'landing')::boolean THEN
    INSERT INTO public.link (src, dst, kind) VALUES (public.core_place_now(), (p->>'setup')::uuid, 110);
  ELSIF (p->>'land_again')::boolean THEN
    PERFORM public.core_land_at(public.core_place_now(), (p->>'setup')::uuid, true);
  END IF;
  PERFORM public.core_release_write(public.core_release_rest(recs), p->'beside');
  PERFORM public.core_release_unlink(p->'dropped');
  PERFORM public.core_release_link(p->'again');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'marks') x LOOP
    PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'substrate', 'stage', e->'stage', 'why', e->'why'), e->>'source');
  END LOOP;
  PERFORM public.core_release_unlink(p->'taken'); PERFORM public.core_release_rights_put(pkg, recs, s0);   -- the change rights it gives
  -- which files it was made from, kept beside the release when anything of it was written
  SELECT x.id INTO inst FROM unnest(recs) x WHERE x.body->>'kind' = 'Installed';
  IF inst IS NOT NULL AND source IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_array_elements((p->'plan') || (p->'beside')) i
       WHERE i->>'state' <> 'same' OR (i->>'unend')::boolean OR i->'links' <> '[]' OR i->'grants' <> '[]') THEN
    PERFORM public.core_release_say(inst, jsonb_strip_nulls(source || jsonb_build_object('kind', 'package_installed', 'package', pkg, 'version', ver,
      'digest', (SELECT x.body->'digest' FROM unnest(recs) x WHERE x.id = inst))), 'git:' || coalesce(left(source->>'commit', 12), 'nogit'));
  END IF;
END$$;
