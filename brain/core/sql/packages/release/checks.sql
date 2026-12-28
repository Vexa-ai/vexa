-- What stands in the way of a release: every reason, not only the first. Each check answers rows of (what, name, why):
--   older        a newer version is in force, or this version with other contents
--   needs        a name nobody answers to, or a package it uses that is not there in a version it can use
--   taken        a name or a record that is another package's
--   declared     a key of the brain that another package declares
--   adopts       a group its identity may not join, for the package did not make it
--   never_runs   an automation that could never act or never be set off
--   closed       a collection said to be closed that somebody else could read
--   apart        a collection with records in it that would begin, or cease, to be kept by every place for itself
--   misfits      a record of somebody else's that does not fit, and cannot be marked so (core_release_plan, release/release.sql)
-- `about` says of every package in the request what the others need to know: {name: {version, ends, uses, names, declares}}.
SET ROLE core_owner;

-- The id at a key of the caller's; NULL for no key.
CREATE FUNCTION core_release_key(me uuid, k text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN k <> '' THEN public.core_apply_id(me, NULL, k) END $$;

-- The live record at a key of the caller's, as JSON; NULL when there is none.
CREATE FUNCTION core_release_body(me uuid, k text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.b2_json(n.body) FROM public.node n WHERE n.id = public.core_release_key(me, k)
     AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) $$;

-- The live record at a key of this place, or of the nearest place above that has one the caller may see.
CREATE FUNCTION core_release_nearest(me uuid, k text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.b FROM (SELECT u.far, public.core_release_body(CASE WHEN u.place = public.core_place_now() THEN me ELSE public.core_keeper(u.place) END, k) AS b
                     FROM public.core_places_up(public.core_place_now()) u WHERE public.core_keeper(u.place) IS NOT NULL) x WHERE x.b IS NOT NULL ORDER BY x.far LIMIT 1 $$;

-- The packages in force beside those of the request, here and at every place above: their Installed record and the release it names.
CREATE FUNCTION core_release_others(me uuid, about jsonb) RETURNS TABLE (package text, installed jsonb, release jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT i.b->>'package', i.b, public.core_release_body(CASE WHEN i.at = public.core_place_now() THEN me ELSE public.core_keeper(i.at) END, 'release:' || (i.b->>'release'))
    FROM (SELECT public.b2_json(n.body) AS b, public.core_place_made(n.id) AS at FROM public.record_head h JOIN public.node n ON n.id = h.node
           WHERE h.kind = 'Installed' AND public.core_may_see(n.id) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) OFFSET 0) i
   WHERE NOT about ? (i.b->>'package') AND i.at IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u) $$;

-- The names a release declares: its own list, or for one that has none its types, their kinds and the labels of its pages.
CREATE FUNCTION core_release_declares(release jsonb, installed jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN jsonb_typeof(release->'names') = 'object' THEN release->'names' ELSE jsonb_build_object(
    'Type', coalesce(release->'types', '[]'), 'Kind', coalesce(release->'types', '[]'),
    'label', coalesce(jsonb_path_query_array(installed, 'lax $.sidebar[*].entries[*].label'), '[]')) END $$;

-- ---- The checks
CREATE FUNCTION core_release_older(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'older', ver, format('%s %s is in force, which is newer than %s', pkg, i->>'version', ver)
    FROM public.core_release_body(me, 'installed:' || lower(pkg)) i
   WHERE public.core_release_version(i->>'version') > public.core_release_version(ver)
  UNION ALL SELECT 'older', ver, format('%s %s is here with other contents: a change needs a new version', pkg, ver)
    FROM unnest(recs) r JOIN public.node n ON n.id = r.id
   WHERE r.body->>'kind' = 'PackageRelease' AND public.b2_json(n.body)->>'digest' IS DISTINCT FROM r.body->>'digest'
  UNION ALL SELECT 'older', ver, format('the setup of %s in force has number %s, and this one %s', pkg, l.version, r.body->>'version')
    FROM unnest(recs) r JOIN public.landed l ON l.scope = public.core_place_now() AND l.name = r.body->>'name'
   WHERE r.body->>'kind' = 'Setup' AND jsonb_typeof(r.body->'version') = 'number' AND (r.body->>'version')::numeric < l.version   -- one Setup a package: an older number on it
$$;

-- How many packages in force at the places below use this one. They keep none from ending: whoever is below could hold it in force for ever.
CREATE FUNCTION core_release_used_below(pkg text) RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  SELECT count(*) FROM public.core_place p JOIN public.node n ON n.id = ANY (ARRAY(SELECT c.node FROM public.core_creator c JOIN public.record_head h ON h.node = c.node AND h.kind = 'PackageRelease' WHERE c.holder = p.keeper))
   WHERE public.core_place_below(p.id, public.core_place_now()) AND public.b2_json(n.body)->'uses' ? pkg
     AND EXISTS (SELECT 1 FROM public.landed l WHERE l.scope = p.id AND l.name = public.b2_json(n.body)->>'package' AND public.core_ended_at(l.setup) IS NULL)
$$;

CREATE FUNCTION core_release_needs(me uuid, pkg text, uses jsonb, recs public.core_release_record[], about jsonb, made uuid[])
RETURNS TABLE (what text, name text, why text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  -- the identity an automation runs as is found through a name with no record of its own
  WITH used AS (SELECT u.key AS name, u.value AS id, min(r.sent) AS by FROM unnest(recs) r, jsonb_each_text(r.names) u WHERE u.key NOT LIKE '@seed:automations:%' GROUP BY 1, 2)
  SELECT 'needs', used.name, format('%s names %s, which nobody declares', used.by, used.name) FROM used
   WHERE used.id IS NULL OR (used.id::uuid <> ALL (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = used.id::uuid AND ((SELECT public.core_is_operator(public.core_caller())) OR public.core_may_see(n.id))))
  UNION ALL SELECT 'needs', u.key, format('%s uses %s %s, and this brain has %s', pkg, u.key, u.value, coalesce(h.v, 'none'))
    FROM jsonb_each_text(uses) u CROSS JOIN LATERAL (SELECT CASE WHEN about ? u.key THEN CASE WHEN NOT (about->u.key->>'ends')::boolean THEN about->u.key->>'version' END
                                                                 ELSE public.core_release_nearest(me, 'installed:' || lower(u.key))->>'version' END AS v) h
   WHERE h.v IS NULL OR NOT public.core_release_satisfies(h.v, u.value)
  UNION ALL SELECT 'needs', pkg, format('%s uses %s: end them together', o.package, pkg)
    FROM (SELECT x.package, x.release->'uses' AS uses FROM public.core_release_others(me, about) x WHERE (about->pkg->>'ends')::boolean
          UNION ALL SELECT a.key, a.value->'uses' FROM jsonb_each(about) a WHERE (about->pkg->>'ends')::boolean AND NOT (a.value->>'ends')::boolean) o
   WHERE jsonb_typeof(o.uses) IN ('object', 'array') AND o.uses ? pkg
$$;

-- A type, kind, flow, connection, tool or label is one package's. A kind or a tool new to this one is asked for in every setup there ever was (setup_name):
-- the records of an ended package are still there. But a package in force gives a name up when its setup in force no longer lists it, and another
-- package of the same place may take it then: its records stay as they are. Three things hold it back: a package that ended gives up nothing;
-- nothing that was in force above is given up to a place below; and a kind stays while records of it lie nowhere but in a collection that
-- a release ended, for they would be the new package's with no place to be found in.
CREATE FUNCTION core_release_taken(me uuid, pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH mine AS MATERIALIZED (SELECT w.key AS sort, x.v AS name FROM jsonb_each(about->pkg->'names') w, jsonb_array_elements_text(w.value) x(v)),
  theirs AS MATERIALIZED (
    SELECT o.package, w.key AS sort, x.v AS name
      FROM (SELECT x.package, public.core_release_declares(x.release, x.installed) AS names FROM public.core_release_others(me, about) x
            UNION ALL SELECT a.key, a.value->'names' FROM jsonb_each(about) a WHERE a.key <> pkg AND NOT (a.value->>'ends')::boolean) o,
           jsonb_each(o.names) w, jsonb_array_elements_text(CASE WHEN jsonb_typeof(w.value) = 'array' THEN w.value ELSE '[]' END) x(v)),
  own AS MATERIALIZED (SELECT s.* FROM public.landed l JOIN public.node n ON n.id = l.setup, public.core_release_setup_names(public.b2_json(n.body)) s
                        WHERE l.scope = public.core_place_now() AND l.name = pkg),
  fresh AS MATERIALIZED (SELECT DISTINCT CASE WHEN m.sort = 'tool' THEN 'tool' ELSE 'Kind' END AS sort, m.name FROM mine m WHERE m.sort IN ('Kind', 'Type', 'tool')
                         EXCEPT SELECT * FROM own),
  setups AS MATERIALIZED (   -- the names other packages' Setups list, from their rows
                          SELECT x.package AS of, x.place = public.core_place_now() AS here, x.sort, x.name
                            FROM (SELECT r.package, r.sort, r.name, m.place FROM fresh f JOIN public.setup_name r ON r.sort = f.sort AND r.mark = md5(f.name)::uuid AND r.name = f.name,
                                         LATERAL (SELECT public.core_place_made(r.setup) AS place OFFSET 0) m
                                   WHERE r.package IS DISTINCT FROM pkg AND public.core_may_see(r.setup) OFFSET 0) x
                           WHERE x.place IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u)
                          UNION   -- what a package's Setup listed once and no longer does, kept at each landing
                          SELECT r.package, r.scope = public.core_place_now(), r.sort, r.name
                            FROM public.landed_name r JOIN public.landed l ON l.scope = r.scope AND l.name = r.package
                           WHERE EXISTS (SELECT 1 FROM fresh) AND r.package IS DISTINCT FROM pkg AND public.core_may_see(l.setup)
                             AND r.scope IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u)),
  live AS MATERIALIZED (SELECT l.name AS of, ARRAY(SELECT s.sort || ' ' || s.name FROM public.core_release_setup_names(public.b2_json(n.body)) s) AS lists FROM public.landed l JOIN public.node n ON n.id = l.setup
                         WHERE l.scope = public.core_place_now() AND EXISTS (SELECT 1 FROM fresh) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = l.setup)),
  held AS MATERIALIZED (SELECT s.of, s.sort, s.name, coalesce(s.here AND s.sort || ' ' || s.name <> ALL (l.lists), false) AS given_up FROM fresh f JOIN setups s USING (sort, name) LEFT JOIN live l ON l.of = s.of)
  SELECT 'taken', m.name, format('the %s %s is already %s''s', m.sort, m.name, min(t.package)) FROM mine m JOIN theirs t USING (sort, name) GROUP BY m.sort, m.name
  UNION ALL SELECT 'taken', h.name, format('a setup of %s has the %s %s', min(h.of), h.sort, h.name) FROM held h
   WHERE NOT h.given_up AND NOT EXISTS (SELECT 1 FROM theirs t WHERE t.name = h.name AND (t.sort = h.sort OR (h.sort = 'Kind' AND t.sort = 'Type'))) GROUP BY h.sort, h.name
  UNION ALL SELECT 'taken', h.name, format('%s gave up the Kind %s, and records of it lie only in a collection that a release ended: bring that collection back first', min(h.of), h.name) FROM held h
   WHERE h.sort = 'Kind' GROUP BY h.name HAVING bool_and(h.given_up) AND EXISTS (
     SELECT 1 FROM public.record_head r WHERE r.kind = h.name AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = r.node)
        AND EXISTS (SELECT 1 FROM public.link l JOIN public.node_end z ON z.node = l.dst WHERE l.src = r.node AND l.kind = 5 AND z.reason = 'retired')
        AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.node AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = l.dst))
        AND public.core_kind_reaches(public.core_place_now(), h.name, r.node))
  UNION ALL SELECT 'taken', h.id::text, format('%s holds %s: one setup an id', h.name, h.id) FROM unnest(recs) r
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(r.body->'holds') = 'array' THEN r.body->'holds' ELSE '[]' END) x(v)
    JOIN public.landed_hold h ON h.id::text = x.v AND h.name <> r.body->>'name' WHERE r.body->>'kind' = 'Setup' AND NOT about ? h.name
  -- a record that is written beside the setup, and is filed in another package's
  UNION ALL SELECT 'taken', r.sent, format('the record %s is %s''s', r.sent, l.name) FROM unnest(recs) r JOIN public.link f ON f.src = r.id AND f.kind = 5
    JOIN public.landed l ON l.setup = f.dst AND l.scope = public.core_place_now() AND l.name <> pkg
   WHERE r.body->>'kind' IN ('Installed', 'PackageRelease') OR NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup')
  -- a Kind another setup in force here declares: one setup a kind (the landing refuses it too, core_land_at)
  UNION ALL SELECT DISTINCT 'taken', r.body->>'name', format('the Kind %s is declared here by %s', r.body->>'name', o.name) FROM unnest(recs) r
    JOIN public.landed_kind lk ON lk.scope = public.core_place_now() AND lk.kname = r.body->>'name' AND lk.fields IS NOT NULL
    JOIN public.landed o ON o.scope = lk.scope AND o.setup = lk.setup AND o.name <> pkg
   WHERE r.body->>'kind' = 'Kind'
$$;

CREATE FUNCTION core_release_declared(pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT 'declared', d.key, format('%s declares %s already: a key is one package''s', d.name, d.key)
    FROM jsonb_array_elements_text(about->pkg->'declares') k JOIN public.landed_decl d ON d.key = k AND d.name <> pkg
   WHERE NOT EXISTS (SELECT 1 FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' AND s.body->>'name' = d.name)
     -- one that gives the key up in this request goes in first
     AND NOT (about ? d.name AND NOT about->d.name->'declares' ? d.key)
  UNION ALL SELECT 'declared', k, format('%s is one for the whole brain: it is declared at the top only', k)
    FROM jsonb_array_elements_text(about->pkg->'declares') k WHERE public.core_place_now() <> '00000000-0000-0000-0000-000000000001'
$$;

-- Every condition of a when, at any depth.
CREATE FUNCTION core_release_leaves(w jsonb) RETURNS SETOF jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x FROM jsonb_path_query(w, 'strict $.** ? (@.type() == "object" && exists (@.path))', silent => true) x $$;

-- An automation writes in its scope as its identity: the scope is there and the identity may change it, by its own right or by that of a group
-- it is in. One that a connection sets off hears it only when the connection is filed in the scope. What another release of the request makes
-- (made) and has not made yet is passed over: the question is asked once more when everything is written, with made empty.
-- At a group the identity is one that the group's own packages made, and nothing is said of a scope that the group does not see.
CREATE FUNCTION core_release_never_runs(me uuid, recs public.core_release_record[], made uuid[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a record; sc uuid; who uuid; hooks text[]; c uuid; grouped boolean := EXISTS (SELECT 1 FROM public.core_place p WHERE p.keeper = me);
BEGIN
  what := 'never_runs';
  FOR a IN SELECT r.* FROM unnest(recs) r WHERE r.body->>'kind' = 'Automation' ORDER BY r.o LOOP
    name := coalesce(a.body->>'name', a.sent);
    sc := CASE WHEN pg_input_is_valid(a.body->>'scope', 'uuid') THEN (a.body->>'scope')::uuid END;
    who := CASE WHEN pg_input_is_valid(a.body->>'run_as', 'uuid') THEN (a.body->>'run_as')::uuid END;
    IF grouped AND NOT coalesce(who = ANY (made) OR EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = who) OR EXISTS (SELECT 1 FROM public.core_creator o WHERE o.node = who AND o.holder = me), false) THEN
      why := format('its identity %s is none that a package made here', coalesce(a.body->>'run_as', '')); RETURN NEXT; CONTINUE;
    ELSIF grouped AND NOT coalesce(sc = ANY (made) OR EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = sc) OR cardinality(public.core_may_see_any(ARRAY[sc])) > 0, false) THEN
      why := format('its scope %s is no record here', coalesce(a.body->>'scope', 'is not said, and')); RETURN NEXT; CONTINUE;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.grants) g WHERE r.id = sc AND g->>'kind' = '3' AND g->>'holder' = who::text) THEN
      IF sc IS NULL OR (sc <> ALL (made) AND public.core_ended_at(sc) IS NOT NULL) OR NOT (sc = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc)) THEN
        why := format('its scope %s is no record here', coalesce(a.body->>'scope', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF who IS NULL OR NOT (who = ANY (made) OR EXISTS (SELECT 1 FROM public.node n WHERE n.id = who)) THEN
        why := format('its identity %s is no record here', coalesce(a.body->>'run_as', 'is not said, and')); RETURN NEXT; CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = sc) THEN CONTINUE;
      ELSIF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = sc AND l.kind = 3 AND l.until IS NULL
                          AND (l.src = who OR EXISTS (SELECT 1 FROM public.closure m WHERE m.node = who AND m.anc = l.src AND m.kind = 1))) THEN
        why := format('its identity %s may not change its scope %s, so it could never write there', who, sc); RETURN NEXT; CONTINUE;
      END IF;
    END IF;
    CONTINUE WHEN a.body#>>'{trigger,on}' IS DISTINCT FROM 'fact' OR a.body#>>'{trigger,kind}' IS DISTINCT FROM 'Connection';
    hooks := ARRAY(SELECT l->>'value' FROM public.core_release_leaves(a.body->'when') l
                    WHERE l->>'path' = 'fact.connection' AND l->>'op' = 'eq' AND jsonb_typeof(l->'value') = 'string');
    IF cardinality(hooks) <> 1 THEN
      why := 'a connection sets it off, and it names none, or more than one'; RETURN NEXT; CONTINUE;
    END IF;
    c := public.core_release_key(me, 'connection:' || hooks[1]);
    CONTINUE WHEN c = ANY (made) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = c) AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = c);
    IF NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = c AND l.dst = sc AND l.kind = 5)
       AND NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.links) l WHERE r.id = c AND l->>'kind' = '5' AND l->>'dst' = sc::text) THEN
      why := format('the connection %s is not filed in its scope, so its events never reach it', hooks[1]); RETURN NEXT;
    END IF;
  END LOOP;
END$$;

-- A closed collection is held by the caller, by who its release lets change it and by the holders it names, and is filed nowhere. A group it
-- names has the members it names and no other, and each joined by their own hand; one named with no members is a person. Of a record the caller
-- may not see nothing is told but that, whatever is true of it. One exception, or no install could go on beside it: a person the release names
-- with no members, who holds the collection already, needs not be seen. The caller sees that holder's id among the collection's rights as it is.
CREATE FUNCTION core_release_open(me uuid, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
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
     AND (SELECT count(*) > jsonb_array_length(g.value) OR coalesce(bool_or(NOT g.value ? j.by::text), false)
            FROM (SELECT l.by FROM public.link l WHERE l.dst = g.key::uuid AND l.kind = 1
                     AND (l.until IS NULL OR l.until > now())) j)   -- every member now, with who joined them
$$;

-- ---- Whether every place keeps its own
-- A collection's `each` is settled once something is filed in it. Records from before stay in the collection itself, and everybody who has the
-- package may see that; and the boxes of one that ceases to be kept so would be read by nobody through it.
CREATE FUNCTION core_release_apart(recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'apart', r.sent, format('%s has records in it: whether every place keeps its own is settled; a new collection takes another name', r.sent)
    FROM unnest(recs) r JOIN public.node n ON n.id = r.id
   WHERE r.body->>'kind' = 'Collection' AND (coalesce(r.body->'each', 'false') = 'true') <> (coalesce(public.b2_json(n.body)->'each', 'false') = 'true')
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.kind = 5 AND (l.dst = n.id OR l.dst IN (SELECT b.box FROM public.core_boxes b WHERE b.of = n.id)))
$$;

-- ---- Whose group it is
-- The setups of a package, ended ones too, that an operator wrote at the package's own keys, the first one made first. From the names'
-- rows, a range of keys by the package's prefix; the transaction that made each one orders them.
CREATE FUNCTION core_release_setups(pkg text) RETURNS TABLE (id uuid, body jsonb, tx xid8) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body), k.tx
    FROM (SELECT 'setup:' || lower(pkg) || '/' AS p) q
    JOIN public.node_key k ON k.key >= q.p AND k.key < q.p || chr(1114111) AND starts_with(k.key, q.p) AND k.how = 1
    JOIN public.node n ON n.id = k.node JOIN public.record_head h ON h.node = n.id
   WHERE h.kind = 'Setup' AND public.core_place_hand(k.by) AND public.core_place_hand(n.by) AND public.b2_json(n.body)->>'name' = pkg $$;

-- The groups that the release in force says its package made. NULL: that release is not there to read, or is not an operator's work.
CREATE FUNCTION core_release_groups_made(me uuid, pkg text) RETURNS text[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN i.b IS NULL THEN '{}'::text[]
              ELSE (SELECT ARRAY(SELECT g #>> '{}' FROM jsonb_array_elements(CASE WHEN jsonb_typeof(x.b->'groups_made') = 'array' THEN x.b->'groups_made' ELSE '[]' END) g
                                  WHERE jsonb_typeof(g) = 'string')
                      FROM (SELECT public.b2_json(n.body) AS b, n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'release:' || (i.b->>'release'))) x
                     WHERE public.core_place_hand(x.by) AND public.core_place_hand((SELECT n.by FROM public.node n WHERE n.id = public.core_release_key(me, 'installed:' || lower(pkg))))
                       AND (EXISTS (SELECT 1 FROM public.landed l WHERE l.scope = public.core_place_now() AND l.name = pkg)
                             OR NOT EXISTS (SELECT 1 FROM public.core_release_setups(pkg)))) END   -- a package without a setup lands nothing
    FROM (SELECT public.core_release_body(me, 'installed:' || lower(pkg)) AS b) i $$;

-- The package made this group in its first install, by the core's own records: made by an operator at this key, in the transaction that made its
-- first setup, which names the group; and changed since by operators only.
CREATE FUNCTION core_release_made_first(pkg text, k text, grp uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node_key g CROSS JOIN LATERAL (SELECT * FROM public.core_release_setups(pkg) s ORDER BY s.tx LIMIT 1) s
    WHERE g.node = grp AND g.how = 1 AND g.key = k AND g.own AND public.core_place_hand(g.by)
      AND g.tx = s.tx AND (coalesce(s.body->'owns' ? k, false) OR coalesce(s.body->'holds' ? grp::text, false))
      AND NOT EXISTS (SELECT 1 FROM public.core_hand_acts(grp) e WHERE e.act = 'edit' AND NOT public.core_place_hand(e.by))) $$;

-- Which groups the package's identity joins ([[identity key, group key]] in the release), and what is wrong with each.
CREATE FUNCTION core_release_adopts(me uuid, pkg text, recs public.core_release_record[]) RETURNS TABLE (what text, name text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE p jsonb; g uuid; i uuid; made text[]; other text; own uuid[];
BEGIN
  what := 'adopts';
  FOR p IN SELECT m FROM unnest(recs) r, jsonb_array_elements(CASE WHEN jsonb_typeof(r.body->'members') = 'array' THEN r.body->'members' ELSE '[]' END) m
            WHERE r.body->>'kind' = 'PackageRelease' LOOP
    name := p->>1; i := public.core_release_at(me, p->>0, NULL); g := public.core_release_at(me, p->>1, NULL);
    own := coalesce(own, ARRAY(SELECT s.id FROM public.core_release_setups(pkg) s) || ARRAY(SELECT r.id FROM unnest(recs) r WHERE r.id IS NOT NULL));
    SELECT s.package INTO other FROM (VALUES ('owns', p->>0), ('owns', p->>1), ('holds', i::text), ('holds', g::text)) a(sort, name)
      JOIN public.setup_name s ON s.sort = a.sort AND s.mark = md5(a.name)::uuid AND s.name = a.name WHERE s.setup <> ALL (own) LIMIT 1;
    IF FOUND THEN why := format('a setup of %s has the group or the identity: a package puts only its own identity in only its own group', other); RETURN NEXT; CONTINUE; END IF;
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = g);     -- this release makes it
    made := public.core_release_groups_made(me, pkg);
    IF made IS NULL THEN why := 'the release in force cannot be read, so nobody knows which groups it made'; RETURN NEXT; CONTINUE; END IF;
    IF p->>1 <> ALL (made) AND NOT public.core_release_made_first(pkg, p->>1, g) THEN
      why := format('the group %s was here before, and this package did not make it', p->>1); RETURN NEXT; CONTINUE;
    END IF;
    why := CASE WHEN (SELECT public.b2_json(n.body)->>'kind' FROM public.node n WHERE n.id = g) IS DISTINCT FROM 'Group' THEN 'it is no group'
                WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = g AND l.kind = 5) THEN 'it is filed in a collection'
                WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = g AND l.kind = 1) THEN 'it is in another group: its identity would see what that group sees' END;
    IF why IS NOT NULL THEN RETURN NEXT; END IF;
  END LOOP;
END$$;

-- Whether the records people have fit the kinds: release/fit.sql. What every Setup lists, by name: setup-names.sql.
