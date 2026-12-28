-- How a release's records are written: what becomes of each record written beside a setup, and the records as they will be
-- written. core_apply (packages/release/release.sql) asks these.
SET ROLE core_owner;

-- ---- The records
-- What becomes of the records written beside a setup, in core_apply_diff's words: {i, id, state, unend, rev, links, grants}, i the place in recs.
-- A release that is here already is history, and stays as it is.
CREATE FUNCTION core_release_beside(recs public.core_release_record[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('i', r.i - 1, 'id', r.id, 'rev', n.rev, 'kind', r.body->>'kind',
      'state', CASE WHEN n.id IS NULL THEN 'create' WHEN r.body->>'kind' = 'PackageRelease' OR public.b2_json(n.body) = r.body THEN 'same' ELSE 'edit' END,
      'unend', EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id),
      'links', (SELECT coalesce(jsonb_agg(l ORDER BY l->'kind', l->>'dst'), '[]') FROM jsonb_array_elements(r.links) l WHERE NOT EXISTS (
          SELECT 1 FROM public.link x WHERE x.src = r.id AND x.dst = (l->>'dst')::uuid AND x.kind = (l->>'kind')::smallint AND (x.until IS NULL OR x.until > now()))),
      'grants', (SELECT coalesce(jsonb_agg(g ORDER BY g->'kind', g->>'holder'), '[]') FROM jsonb_array_elements(r.grants) g WHERE NOT EXISTS (
          SELECT 1 FROM public.link x WHERE x.src = (g->>'holder')::uuid AND x.dst = r.id AND x.kind = (g->>'kind')::smallint AND (x.until IS NULL OR x.until > now())))) ORDER BY r.i), '[]')
    FROM unnest(recs) WITH ORDINALITY r(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) LEFT JOIN public.node n ON n.id = r.id $$;

-- Links ended: [{"src", "dst", "kind"}]. One that is not there is nothing to end.
CREATE FUNCTION core_release_unlink(ls jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  DELETE FROM public.link l USING (SELECT DISTINCT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind FROM jsonb_array_elements(ls) x) e
   WHERE l.src = e.src AND l.dst = e.dst AND l.kind = e.kind $$;

-- Links made: memberships, then rights, then filings, then the rest, so that each finds the rights it stands on. A right whose time is over
-- stays over: whoever set its end decided it, and the release's answer lists it among the grants not standing. The walls are asked here what no law asks: a link of a package ends at a record the caller may see.
CREATE FUNCTION core_release_link(ls jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE part int[]; hidden uuid;
BEGIN
  IF jsonb_array_length(ls) = 0 THEN RETURN; END IF;
  WITH w AS (SELECT DISTINCT (x->>'dst')::uuid AS dst FROM jsonb_array_elements(ls) x WHERE (x->>'kind')::int = 4 OR (x->>'kind')::int >= 100)
  SELECT w.dst INTO hidden FROM w WHERE w.dst <> ALL (public.core_may_see_any(ARRAY(SELECT w.dst FROM w))) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a link to %: not there, or not yours to see', hidden USING ERRCODE = '42501'; END IF;
  FOREACH part SLICE 1 IN ARRAY ARRAY[[1, 1], [2, 3], [5, 5], [4, 4], [6, 32767]] LOOP
    INSERT INTO public.link (src, dst, kind)
      SELECT e.src, e.dst, e.kind FROM (SELECT (x->>'src')::uuid AS src, (x->>'dst')::uuid AS dst, (x->>'kind')::smallint AS kind, min(o) AS o
                                          FROM jsonb_array_elements(ls) WITH ORDINALITY y(x, o) GROUP BY 1, 2, 3) e
       WHERE e.kind BETWEEN part[1] AND part[2] AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = e.src AND l.dst = e.dst AND l.kind = e.kind) ORDER BY e.o;
  END LOOP;
END$$;

-- Records written as the plan says: made, brought back, edited, then linked. A record is made one at a time, for its key is proved as it is made.
CREATE FUNCTION core_release_write(recs public.core_release_record[], plan jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE r record; made record; c bigint;
BEGIN
  FOR r IN SELECT x.*, (p.e->>'id')::uuid AS at FROM jsonb_array_elements(plan) WITH ORDINALITY p(e, n) JOIN unnest(recs) WITH ORDINALITY
             x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) ON x.i = (p.e->>'i')::int + 1
            WHERE p.e->>'state' = 'create' ORDER BY p.n LOOP
    IF r.space IS NULL THEN SELECT * INTO made FROM public.core_node_key(r.key, r.said);
    ELSE SELECT * INTO made FROM public.core_node_space_key(r.space, r.key, r.said); END IF;
    IF NOT made.created OR made.id <> r.at THEN RAISE EXCEPTION 'a record appeared at % meanwhile: look again', r.sent USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since'; END IF;
  END LOOP;
  PERFORM public.core_unend((e->>'id')::uuid, 'apply') FROM jsonb_array_elements(plan) e WHERE (e->>'unend')::boolean;
  UPDATE public.node n SET body = x.said, rev = (e->>'rev')::int + 1
    FROM jsonb_array_elements(plan) e JOIN unnest(recs) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i) ON x.i = (e->>'i')::int + 1
   WHERE n.id = x.id AND e->>'state' = 'edit';
  GET DIAGNOSTICS c = ROW_COUNT;
  IF c <> (SELECT count(*) FROM jsonb_array_elements(plan) e WHERE e->>'state' = 'edit') THEN
    RAISE EXCEPTION 'a record to change is gone: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since';
  END IF;
  PERFORM public.core_release_link(public.core_release_adds(plan));
END$$;

-- The records as they go in when a package keeps its Setup (core_apply_kept_setup): the release's Setup is the one in force, and so is every
-- link, grant and name that leads to it.
CREATE FUNCTION core_release_one_setup(recs public.core_release_record[], heads jsonb) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE s public.core_release_record; kept uuid; i int;
BEGIN
  FOR s IN SELECT x.* FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup' LOOP
    kept := public.core_apply_kept_setup(heads->(s.rel - 1)->>'package', s.grants);
    CONTINUE WHEN kept IS NULL OR kept = s.id OR EXISTS (SELECT 1 FROM unnest(recs) x WHERE x.id = kept)
               OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = s.id);   -- this version's own Setup, written and waiting, lands
    FOR i IN 1 .. cardinality(recs) LOOP
      CONTINUE WHEN recs[i].rel <> s.rel;
      IF recs[i].id = s.id THEN recs[i].id := kept; END IF;
      recs[i].links := replace(recs[i].links::text, s.id::text, kept::text)::jsonb;
      recs[i].grants := replace(recs[i].grants::text, s.id::text, kept::text)::jsonb;
      recs[i].names := replace(recs[i].names::text, s.id::text, kept::text)::jsonb;
    END LOOP;
  END LOOP;
  RETURN recs;
END$$;

-- The links and grants of a plan as links.
CREATE FUNCTION core_release_adds(plan jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(z.l ORDER BY z.o, z.h, z.p), '[]') FROM (
    SELECT jsonb_build_object('src', e->>'id', 'dst', l->>'dst', 'kind', l->'kind') AS l, o, 0 AS h, p
      FROM jsonb_array_elements(plan) WITH ORDINALITY i(e, o), jsonb_array_elements(e->'links') WITH ORDINALITY x(l, p)
    UNION ALL SELECT jsonb_build_object('src', g->>'holder', 'dst', e->>'id', 'kind', g->'kind'), o, 1, p
      FROM jsonb_array_elements(plan) WITH ORDINALITY i(e, o), jsonb_array_elements(e->'grants') WITH ORDINALITY x(g, p)) z $$;

-- What is said on a record, by someone who may change it.
CREATE FUNCTION core_release_say(n uuid, body jsonb, source text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT (public.core_may_see(n) AND public.core_may_change(n)) THEN
    RAISE EXCEPTION 'caller % may not say % on node %', public.core_caller(), body->>'kind', n USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (n, body, source);
END$$;

-- ---- What a release says about itself, made ready
-- The records as they will be written: a record written once keeps what people made of it, but for the fields the package still owns; a refusing kind
-- is written as a warning while records do not fit it, and once in force stays as it is; the release names the groups its package made.
CREATE FUNCTION core_release_ready(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS public.core_release_record[] LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.core_release_record; i int; old text; ob jsonb; moved jsonb; was jsonb; st uuid; landed boolean; made text[];
BEGIN
  SELECT x.id INTO st FROM unnest(recs) x WHERE x.body->>'kind' = 'Setup';
  landed := EXISTS (SELECT 1 FROM public.landed l WHERE l.setup = st AND l.scope = public.core_place_now()   -- this very version in force
                      AND to_jsonb(l.version) = (SELECT x.body->'version' FROM unnest(recs) x WHERE x.id = st));
  FOR i IN 1 .. cardinality(recs) LOOP
    r := recs[i];
    IF r.once THEN
      SELECT n.body, public.b2_json(n.body) INTO old, ob FROM public.node n WHERE n.id = r.id AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id);
      IF NOT FOUND THEN CONTINUE; END IF;
      SELECT coalesce(jsonb_object_agg(f, r.body->f), '{}') INTO moved FROM unnest(r.owns) f WHERE r.body ? f AND ob->f IS DISTINCT FROM r.body->f;
      IF moved <> '{}' THEN
        IF ob->>'version' ~ '^v[0-9]{1,9}$' THEN moved := moved || jsonb_build_object('version', 'v' || (substr(ob->>'version', 2)::bigint + 1)); END IF;
        IF ob ? 'last_change' OR r.body ? 'last_change' THEN moved := moved || '{"last_change": "The package updated the default"}'; END IF;
        old := public.core_release_with(old, moved);
      END IF;
      r.said := old; r.body := public.b2_json(old);
    ELSIF r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2' THEN
      SELECT public.b2_json(n.body) INTO was FROM public.node n WHERE n.id = r.id;
      IF (CASE WHEN landed THEN FOUND AND was->>'mode' IS DISTINCT FROM 'refuse' ELSE public.core_release_waits(r.body) > 0 END) THEN
        r.said := public.core_release_without(r.said, 'mode'); r.body := r.body - 'mode';
      END IF;
    ELSIF r.body->>'kind' = 'PackageRelease' AND NOT r.body ? 'groups_made' THEN
      made := ARRAY(SELECT DISTINCT g FROM (
        SELECT unnest(public.core_release_groups_made(me, pkg)) AS g
        UNION SELECT m->>1 FROM jsonb_array_elements(CASE WHEN jsonb_typeof(r.body->'members') = 'array' THEN r.body->'members' ELSE '[]' END) m
        UNION SELECT q.sent FROM unnest(recs) q WHERE q.body->>'kind' = 'Group' AND q.space IS NULL AND position('@' IN q.sent) = 0
                 AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = q.id)) z WHERE g IS NOT NULL ORDER BY g);
      IF cardinality(made) > 0 THEN
        r.said := public.core_release_with(r.said, jsonb_build_object('groups_made', made)); r.body := r.body || jsonb_build_object('groups_made', made);
      END IF;
    ELSE CONTINUE;
    END IF;
    recs[i] := r;
  END LOOP;
  RETURN recs;
END$$;
