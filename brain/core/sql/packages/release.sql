-- Putting releases in force in one call: every record of every package named, in one transaction, or nothing.
--
--   core_apply(releases, looked_at, only_try, only_these, at)
--
-- at: the place where they then hold, and at every place below it (places.sql). Everyone, when it is not said.
--
-- It looks (only_try), or writes what was looked at (looked_at: the digest of that answer), or writes if nothing but the kinds of change
-- named would happen (only_these: new, changed, gone, gains, loses, misfits). Misfits are those that would be marked, and, when anything would
-- change, those of a kind that more than a tenth of its records do not fit, the ones an erase left that nobody may mark too: `fit` counts them, so
-- a write in one call stops where a person who had read `fit` would be asked. A look writes everything and takes it back, so what the write would
-- meet, the look meets too. The answer:
--   changes      [{package, key, change}]        new, changed or gone
--                a key may stand for a record that the release does not name: one that goes, or one that others filed in a setup that waited
--   access       [{who, may, record, moves}]     who gains or loses see, change or member
--   fit          [{kind, records, misfits, why}] the records people have, against the kinds the releases describe
--   marked       [{package, record, stage, why}] the records of others that are moved one stage on, below
--   in_the_way   [{package, what, name, why}]    release-checks.sql; with anything here nothing is written
--   digest       of all this, of each text that is written and of each revision it replaces
--
-- Refused with 23514, the constraint saying which: apply_changed_since (this brain or the request is not what was looked at),
-- apply_in_the_way, apply_not_only_these. The detail is the answer.
--
-- Every write is the caller's: the same functions and triggers judge each row as when it is written alone.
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

-- Links made: memberships, then rights, then filings, then the rest, so that each finds the rights it stands on. A right whose time is over is
-- renewed. The walls are asked here what no law asks: a link of a package ends at a record the caller may see.
CREATE FUNCTION core_release_link(ls jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE part int[]; hidden uuid;
BEGIN
  IF jsonb_array_length(ls) = 0 THEN RETURN; END IF;
  WITH w AS (SELECT DISTINCT (x->>'dst')::uuid AS dst FROM jsonb_array_elements(ls) x WHERE (x->>'kind')::int = 4 OR (x->>'kind')::int >= 100)
  SELECT w.dst INTO hidden FROM w WHERE w.dst <> ALL (public.core_may_see_any(ARRAY(SELECT w.dst FROM w))) LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'a link to %: not there, or not yours to see', hidden USING ERRCODE = '42501'; END IF;
  UPDATE public.link l SET until = NULL FROM jsonb_array_elements(ls) x
   WHERE l.src = (x->>'src')::uuid AND l.dst = (x->>'dst')::uuid AND l.kind = (x->>'kind')::smallint AND l.kind IN (2, 3) AND l.until <= now();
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
    RAISE EXCEPTION 'caller % may not write on node %', public.core_caller(), n USING ERRCODE = '42501';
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

-- ---- What the last release had, and this one has not
-- Links that end, [{"src", "dst", "kind"}]: a membership its identity had, a right one of its Groups had on one of its Collections (the list
-- `rights`), everyone's sight of a record it made public, and everyone's sight of the replaced release itself (never of the one this release is
-- kept against).
CREATE FUNCTION core_release_dropped(me uuid, pkg text, ver text, release jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH i AS (SELECT public.core_release_body(me, 'installed:' || lower(pkg))->>'release' AS r),
  o AS (SELECT i.r, public.core_release_body(me, 'release:' || i.r) AS b FROM i WHERE i.r IS NOT NULL AND i.r <> pkg || '@' || ver OR release IS NULL),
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
  SELECT CASE WHEN public.core_pkg_rows() THEN EXISTS (SELECT 1 FROM public.node_key k WHERE k.node = n)
              ELSE EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' IN ('node.create', 'node.key', 'key.alias') AND f.body->>'key' IS NOT NULL) END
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
  -- the stage first: nearly every record has none, and then nothing else of it is read
  q AS MATERIALIZED (SELECT h.node AS id, public.core_release_stage(h.node) AS stage, t.kind FROM (SELECT DISTINCT r.body->>'name' AS kind FROM unnest(recs) r WHERE r.body->>'kind' = 'Type') t
                      CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = t.kind OFFSET 0) h),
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

-- ---- One release
-- {plan, beside, dropped, ended, marks, fit, base, landing, ways, held}: all that one release would do, read before any of it is written. ways: why the
-- database could not even compare it; held: the records of others that cannot be marked, for the right their maker has or gave is the maker's to end;
-- passed: the records of others an erase left that nobody may change (records/erase.sql): they are said, not marked, and hold nothing.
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
    'beside', public.core_release_beside(public.core_release_rest(recs)), 'dropped', CASE WHEN rel IS NULL THEN '[]' ELSE public.core_release_dropped(me, pkg, ver, rel) END, 'again', again, 'fit', f, 'marks', marks, 'passed', passed,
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
  e AS (SELECT o.*, public.b2_json(n.body)->>'kind' AS kind, CASE WHEN public.core_pkg_rows() THEN public.core_pkg_made_key(n.id)->>'key' ELSE
                (SELECT f.body->>'key' FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) END AS key
          FROM o JOIN public.node n ON n.id = o.id WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.id)
           AND (o.o > 1 OR public.core_release_may_end(n.id, public.b2_json(n.body)))
           -- another package holds it too: it stays
           AND NOT EXISTS (SELECT 1 FROM public.link x JOIN public.landed y ON y.setup = x.dst AND y.scope = public.core_place_now() WHERE x.src = o.id AND x.kind = 5 AND y.name <> pkg))
  SELECT jsonb_build_object('ways', '[]'::jsonb, 'plan', '[]'::jsonb, 'base', (SELECT jsonb_build_object('setup', l.setup, 'version', l.version) FROM l), 'landing', false, 'moved', '[]'::jsonb,
    'ended', coalesce((SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('id', e.id, 'key', e.key, 'says', CASE WHEN e.kind IN ('Automation', 'Contribution') THEN 'retired with ' || pkg || ' ' || ver END))
                                        ORDER BY e.o, e.id) FROM e), '[]'),
    'beside', '[]'::jsonb, 'dropped', public.core_release_dropped(me, pkg, ver, NULL), 'again', '[]'::jsonb, 'fit', '[]'::jsonb, 'marks', '[]'::jsonb, 'taken', '[]'::jsonb) $$;

-- The plan of one release, written.
CREATE FUNCTION core_release_do(me uuid, pkg text, ver text, recs public.core_release_record[], p jsonb, source jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE rname text := pkg || '@' || ver; e jsonb; r record; inst uuid;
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
    PERFORM public.b2_land_at(public.core_place_now(), (p->>'setup')::uuid, true);
  END IF;
  PERFORM public.core_release_write(public.core_release_rest(recs), p->'beside');
  PERFORM public.core_release_unlink(p->'dropped');
  PERFORM public.core_release_link(p->'again');
  FOR e IN SELECT x FROM jsonb_array_elements(p->'marks') x LOOP
    PERFORM public.core_release_say((e->>'id')::uuid, jsonb_build_object('kind', 'substrate', 'stage', e->'stage', 'why', e->'why'), e->>'source');
  END LOOP;
  PERFORM public.core_release_unlink(p->'taken');
  -- which files it was made from, kept beside the release when anything of it was written
  SELECT x.id INTO inst FROM unnest(recs) x WHERE x.body->>'kind' = 'Installed';
  IF inst IS NOT NULL AND source IS NOT NULL AND EXISTS (SELECT 1 FROM jsonb_array_elements((p->'plan') || (p->'beside')) i
       WHERE i->>'state' <> 'same' OR (i->>'unend')::boolean OR i->'links' <> '[]' OR i->'grants' <> '[]') THEN
    PERFORM public.core_release_say(inst, jsonb_strip_nulls(source || jsonb_build_object('kind', 'package_installed', 'package', pkg, 'version', ver,
      'digest', (SELECT x.body->'digest' FROM unnest(recs) x WHERE x.id = inst))), 'git:' || coalesce(left(source->>'commit', 12), 'nogit'));
  END IF;
END$$;

-- ---- Packages that name each other
-- Releases go in as they are listed, and a link needs both its ends. The links and grants of a release whose other end only a later one makes:
-- [{"id", "key", "links", "grants"}]. They wait until every release of the request is written. ids, rels: every record of the request and its release.
CREATE FUNCTION core_release_waiting(recs public.core_release_record[], ids uuid[], rels int[]) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH at AS (SELECT e.id, min(e.rel) AS rel FROM unnest(ids, rels) e(id, rel) GROUP BY e.id),
  later AS MATERIALIZED (SELECT at.id::text AS id FROM at WHERE at.rel > (SELECT min(r.rel) FROM unnest(recs) r) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = at.id))
  SELECT coalesce(jsonb_agg(jsonb_build_object('id', w.id, 'key', w.sent, 'links', w.ls, 'grants', w.gs) ORDER BY w.o), '[]') FROM (
    SELECT r.id, r.sent, r.o, (SELECT coalesce(jsonb_agg(l), '[]') FROM jsonb_array_elements(r.links) l WHERE l->>'dst' IN (SELECT id FROM later)) AS ls,
           (SELECT coalesce(jsonb_agg(g), '[]') FROM jsonb_array_elements(r.grants) g WHERE g->>'holder' IN (SELECT id FROM later)) AS gs
      FROM unnest(recs) r WHERE EXISTS (SELECT 1 FROM later)) w WHERE w.ls <> '[]' OR w.gs <> '[]' $$;

-- The records without what waits.
CREATE FUNCTION core_release_until_then(recs public.core_release_record[], waits jsonb) RETURNS public.core_release_record[] LANGUAGE plpgsql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE i int; w jsonb;
BEGIN
  IF waits = '[]' THEN RETURN recs; END IF;
  FOR i IN 1 .. cardinality(recs) LOOP
    SELECT x INTO w FROM jsonb_array_elements(waits) x WHERE x->>'id' = recs[i].id::text;
    CONTINUE WHEN NOT FOUND;
    recs[i].links := (SELECT coalesce(jsonb_agg(l ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].links) WITH ORDINALITY x(l, o) WHERE NOT w->'links' @> jsonb_build_array(l));
    recs[i].grants := (SELECT coalesce(jsonb_agg(g ORDER BY o), '[]') FROM jsonb_array_elements(recs[i].grants) WITH ORDINALITY x(g, o) WHERE NOT w->'grants' @> jsonb_build_array(g));
  END LOOP;
  RETURN recs;
END$$;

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
    UNION ALL SELECT coalesce((SELECT m.key FROM (SELECT CASE WHEN public.core_pkg_rows() THEN public.core_pkg_made_key(x.id)->>'key' ELSE
                                    (SELECT f.body->>'key' FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'kind' IS NULL AND f.body->>'op' = 'node.create' LIMIT 1) END AS key) m
                                  WHERE public.core_release_key(public.core_caller(), m.key) = x.id AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.sent = m.key)), x.id::text),
                     'changed', 1, 0 FROM others x WHERE x.seen
    UNION ALL SELECT 'records filed in it that you may not see: ' || count(*), 'changed', 2, 0 FROM others x WHERE NOT x.seen HAVING count(*) > 0
    UNION ALL SELECT coalesce(e->>'key', e->>'id'), 'gone', 3, n FROM jsonb_array_elements(p->'ended') WITH ORDINALITY x(e, n)) z $$;

-- ---- The call
CREATE FUNCTION core_apply_busy() RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'another release is being looked at or put in force: nothing was written, ask again when it is done' USING ERRCODE = '55P03', CONSTRAINT = 'apply_another_runs';
END$$;

-- As whoever the place's records belong to (core_place_enter).
CREATE FUNCTION core_apply_here(releases json, looked_at text, only_try boolean, only_these text[]) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE here text := CASE WHEN public.core_place_now() = '00000000-0000-0000-0000-000000000001' THEN '' ELSE '@' || public.core_place_now() END;
        me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one call at a time at each place, a look too, before any other lock; and at the top none beside a write of core_apply_diff's of the same package.
  -- A second one is told so at once: to wait here would hold its connection for as long as the first one runs. A call at another place, above, below
  -- or beside, is not held up and is not told: whoever looks at a release at a group of their own could else keep everybody's from going in
  IF NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here)) OR EXISTS (
       SELECT 1 FROM jsonb_array_elements(heads) e WHERE NOT pg_try_advisory_xact_lock(20261217, hashtext('apply' || here || ':' || (e->>'package')))) THEN
    PERFORM public.core_apply_busy();
  END IF;
  -- a Setup that may be kept holds still from its check to the end: a right someone writes on it, or anything else linked to it, waits for this
  IF public.core_one_setup() THEN
    PERFORM 1 FROM public.node n WHERE n.id IN (SELECT l.setup FROM public.landed l, jsonb_array_elements(heads) e
                                                 WHERE l.scope = public.core_place_now() AND l.name = e->>'package') FOR UPDATE;
  END IF;
  every := public.core_release_one_setup(public.core_release_read(me, releases), heads);
  SELECT x.sent INTO mgr FROM unnest(every) x WHERE (x.body->>'kind' = 'Setup' AND x.body->>'name' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR (x.body->>'kind' IN ('Installed', 'PackageRelease') AND x.body->>'package' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR EXISTS (SELECT 1 FROM public.node n, public.b2_json(n.body) b WHERE n.id = x.id AND b->>'kind' IN ('Setup', 'Installed', 'PackageRelease')   -- what stands there now
                  AND CASE b->>'kind' WHEN 'Setup' THEN b->>'name' ELSE b->>'package' END <> heads->(x.rel - 1)->>'package') LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record % is another package''s: each names the package of its release', left(mgr, 80) USING ERRCODE = '22023'; END IF;
  SELECT array_agg(x.id ORDER BY i), array_agg(x.rel ORDER BY i) INTO made, made_in FROM unnest(every) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i);
  made := coalesce(made, '{}');
  parts := ARRAY(SELECT ROW(h.o, coalesce(y.recs, '{}'))::public.core_release_part FROM generate_series(1, jsonb_array_length(heads)) h(o)
                   LEFT JOIN (SELECT x.rel, array_agg(x ORDER BY x.o) AS recs FROM unnest(every) x GROUP BY x.rel) y ON y.rel = h.o ORDER BY h.o);
  every := NULL;
  SELECT jsonb_object_agg(e->>'package', jsonb_build_object('version', e->'version', 'ends', e->'ends', 'uses', e->'uses', 'names', public.core_release_declares(coalesce(y.release, '{}'), y.installed), 'declares', y.declares))
    INTO about FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) CROSS JOIN LATERAL (
      SELECT (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'PackageRelease'))[1] AS release, (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'Installed'))[1] AS installed,
             (SELECT coalesce(jsonb_agg(DISTINCT k), '[]') FROM unnest(parts[j.o].recs) x CROSS JOIN LATERAL (
                SELECT x.body->>'key' WHERE x.body->>'kind' = 'GlobalDeclaration'
                UNION SELECT jsonb_object_keys(x.body->'declares') WHERE x.body->>'kind' = 'Installed' AND jsonb_typeof(x.body->'declares') = 'object') d(k) WHERE k IS NOT NULL) AS declares
        FROM unnest(parts[j.o].recs) x) y;
  BEGIN
    FOR r IN SELECT o, e->>'package' AS pkg, e->>'version' AS ver, e->'uses' AS uses, nullif(e->'source', 'null') AS source FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
      recs := parts[r.o].recs;
      SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.what, c.name, c.why), '[]') INTO w FROM (
        SELECT * FROM public.core_release_needs(me, r.pkg, r.uses, recs, about, made)
        UNION SELECT * FROM public.core_release_older(me, r.pkg, r.ver, recs) WHERE cardinality(recs) > 0
        UNION SELECT 'older', r.ver, format('%s is in force in version %s', r.pkg, coalesce(i->>'version', 'none')) FROM public.core_release_body(me, 'installed:' || lower(r.pkg)) i
               WHERE cardinality(recs) = 0 AND i->>'version' <> r.ver
        UNION SELECT * FROM public.core_release_taken(me, r.pkg, recs, about) WHERE cardinality(recs) > 0
        UNION SELECT * FROM public.core_release_declared(r.pkg, recs, about)
        UNION SELECT * FROM public.core_release_never_runs(me, recs, made)
        UNION SELECT * FROM public.core_release_open(me, recs)
        UNION SELECT * FROM public.core_release_apart(recs)
        UNION SELECT * FROM public.core_release_adopts(me, r.pkg, recs)) c;
      IF cardinality(recs) = 0 THEN p := public.core_release_leaves_with(me, r.pkg, r.ver);
      ELSE
        waits := public.core_release_waiting(recs, made, made_in);
        late := late || (SELECT coalesce(jsonb_agg(x || jsonb_build_object('package', r.pkg, 'state', 'same')), '[]') FROM jsonb_array_elements(waits) x);
        recs := public.core_release_ready(me, r.pkg, r.ver, public.core_release_until_then(recs, waits));
        p := public.core_release_plan(me, r.pkg, r.ver, recs);
        w := w || coalesce((SELECT jsonb_agg(x) FROM jsonb_array_elements(p->'ways') x WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(w) y WHERE y->>'what' = 'taken' AND y->>'name' = x->>'name')), '[]');
      END IF;
      ways := ways || w || coalesce(p->'held', '[]');
      CONTINUE WHEN jsonb_array_length(p->'ways') > 0;
      changes := changes || public.core_release_changes(r.pkg, recs, p);
      access := access || public.core_release_access(me, recs, p);
      fit := fit || coalesce((SELECT jsonb_agg(jsonb_build_object('kind', f->'kind', 'records', f->'records', 'misfits', jsonb_array_length(f->'misfits'), 'why', f#>'{misfits,0,why,0}') ORDER BY f->>'kind')
                                FROM jsonb_array_elements(p->'fit') f), '[]');
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks' || coalesce(p->'passed', '[]')) WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      -- And what is filed already in a setup that comes into force, whoever may see it: which records, and which revision of each
      deeper := deeper || jsonb_build_object('filed', (SELECT jsonb_agg(DISTINCT jsonb_build_array(n.id, n.rev)) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean),
                                             'plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR (p->>'land_again')::boolean OR p ? 'leaving' OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
        PERFORM public.core_kind_locks('{1,5,110}', '{}'); locked := true;
      END IF;
      PERFORM public.core_release_do(me, r.pkg, r.ver, recs, p, r.source);
    END LOOP;
    IF jsonb_array_length(ways) = 0 AND late <> '[]' THEN                             -- both ends are there now
      access := access || public.core_release_access(me, '{}', jsonb_build_object('plan', late, 'beside', '[]'::jsonb, 'again', '[]'::jsonb, 'moved', '[]'::jsonb, 'dropped', '[]'::jsonb, 'taken', '[]'::jsonb));
      changes := changes || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', x->'package', 'key', x->'key', 'change', 'changed') ORDER BY o), '[]') FROM jsonb_array_elements(late) WITH ORDINALITY z(x, o)
                              WHERE NOT changes @> jsonb_build_array(jsonb_build_object('package', x->'package', 'key', x->'key')));
      deeper := deeper || jsonb_build_object('late', late);
      PERFORM public.core_release_link(public.core_release_adds(late));
    END IF;
    IF jsonb_array_length(ways) = 0 THEN                                              -- asked of what is there now
      FOR r IN SELECT o, e->>'package' AS pkg FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
        ways := ways || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.name, c.why), '[]')
                           FROM public.core_release_never_runs(me, parts[r.o].recs, '{}') c);
      END LOOP;
    END IF;
    answer := jsonb_build_object('changes', changes, 'access', access, 'fit', fit, 'marked', marked, 'in_the_way', ways);
    answer := answer || jsonb_build_object('digest', encode(sha256(convert_to((answer || jsonb_build_object('fit', public.core_release_uncounted(fit), 'deeper', deeper))::text, 'UTF8')), 'hex'));
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;
  EXCEPTION WHEN SQLSTATE '22023' THEN                       -- everything the look wrote is taken back
    IF looked THEN RETURN answer || '{"dry_run": true}'; END IF;
    RAISE;
  END;
  IF looked_at <> answer->>'digest' THEN
    RAISE EXCEPTION 'what would happen is not what was looked at: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since', DETAIL = answer::text;
  ELSIF jsonb_array_length(ways) > 0 THEN
    RAISE EXCEPTION 'it cannot go in: %', (SELECT string_agg(format('%s: %s', x->>'package', x->>'why'), '; ') FROM jsonb_array_elements(ways) x)
      USING ERRCODE = '23514', CONSTRAINT = 'apply_in_the_way', DETAIL = answer::text;
  ELSIF only_these IS NOT NULL THEN
    kinds := ARRAY(SELECT DISTINCT k FROM (SELECT x->>'change' FROM jsonb_array_elements(changes) x UNION SELECT x->>'moves' FROM jsonb_array_elements(access) x
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")'
                                              OR ((changes <> '[]' OR access <> '[]') AND EXISTS (SELECT 1 FROM jsonb_array_elements(fit) f WHERE (f->>'misfits')::bigint * 10 > (f->>'records')::bigint))) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

-- The one way in, whatever is put in force and wherever: at the top an operator's, at a group that of the one who made it. The same release goes in at
-- any place, unchanged. Who asked is kept beside the package, for below the top the writer is the keeper.
CREATE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL,
                           at uuid DEFAULT '00000000-0000-0000-0000-000000000001') RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE asks uuid := public.core_caller(); me uuid; answer jsonb; looked boolean := false; r record; still jsonb; let jsonb;
BEGIN
  BEGIN
    IF NOT public.core_may_publish(at) THEN PERFORM public.core_place_enter(at); END IF;           -- says who may
    -- one at a time at a group, and one at a time for a person, however many groups they made
    IF at <> '00000000-0000-0000-0000-000000000001' AND NOT (pg_try_advisory_xact_lock(20261217, hashtext('apply@' || at)) AND pg_try_advisory_xact_lock(20261217, hashtext('apply by ' || asks)))
      THEN PERFORM public.core_apply_busy(); END IF;
    me := public.core_place_enter(at); let := public.core_boxes_let(at);
    answer := public.core_apply_here(releases, looked_at, only_try, only_these);
    IF at <> '00000000-0000-0000-0000-000000000001' THEN PERFORM public.core_boxes_follow(at, let); END IF;
    SET CONSTRAINTS public.b2_node_filed IMMEDIATE; SET CONSTRAINTS public.b2_node_filed DEFERRED;     -- its records are met with their kinds here, and not after the answer
    -- what is ended does not wait for the places below that use it: they are counted
    SELECT jsonb_agg(jsonb_build_object('package', x.pkg, 'packages', x.n) ORDER BY x.pkg) INTO still
      FROM (SELECT e->>'package' AS pkg, public.core_release_used_below(e->>'package') AS n FROM json_array_elements(releases) e WHERE json_array_length(e->'records') = 0) x WHERE x.n > 0;
    IF still IS NOT NULL THEN answer := answer || jsonb_build_object('used_below', still); END IF;
    IF at <> '00000000-0000-0000-0000-000000000001' THEN                                         -- a group's automations may do less than everyone's
      SELECT jsonb_agg(jsonb_build_object('key', x.k, 'why', x.why)) INTO still
        FROM (SELECT a->'key' AS k, public.core_not_at_a_group(public.b2_json(a->>'body')) AS why FROM json_array_elements(releases) e, jsonb_array_elements((e->'records')::jsonb) a
               WHERE public.b2_json(a->>'body')->>'kind' = 'Automation') x WHERE x.why IS NOT NULL;
      IF still IS NOT NULL THEN answer := answer || jsonb_build_object('do_not_run', still); END IF;
    END IF;
    IF me <> asks AND NOT only_try THEN
      FOR r IN SELECT public.core_release_key(me, 'installed:' || lower(e->>'package')) AS id FROM json_array_elements(releases) e WHERE json_array_length(e->'records') > 0 LOOP
        PERFORM public.core_release_say(r.id, jsonb_build_object('kind', 'put_in_force', 'asked_by', asks), 'install');
      END LOOP;
    END IF;
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;     -- a place's first look leaves no keeper behind
  EXCEPTION WHEN SQLSTATE '22023' THEN IF NOT looked THEN RAISE; END IF;
  END;
  PERFORM set_config('core.caller', asks::text, true);
  RETURN answer;
END$$;

GRANT EXECUTE ON FUNCTION core_apply(json, text, boolean, text[], uuid) TO core_app;
