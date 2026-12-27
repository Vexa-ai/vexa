-- What         a kind or a tool passes to another package of the same place once the first has given it up
-- Rows         none is written, changed or deleted by the step; three functions are replaced
-- Access       nobody sees or changes anything they could not before. Whoever may put packages in force at a place may let one there take a name that
--              another there has given up. A name of a package that ended, of one above and of another group stays held, as before
-- Way back     a new step with core_release_taken as it stood in 133.sql and b2_in as it stood in 133.sql, and core_apply_adoptable as it stood in 133.sql; a kind that passed meanwhile stays where it is
-- from_sql: 85a7e07b1dcb4b9d
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_release_taken(me uuid, pkg text, recs public.core_release_record[], about jsonb) RETURNS TABLE (what text, name text, why text)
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
  setups AS MATERIALIZED (SELECT b->>'name' AS of, x.place = public.core_place_now() AS here, s.*
                            FROM (SELECT public.b2_json(n.body) AS b, m.place FROM public.record_head h JOIN public.node n ON n.id = h.node, LATERAL (SELECT public.core_place_made(n.id) AS place OFFSET 0) m
                                    WHERE h.kind = 'Setup' AND EXISTS (SELECT 1 FROM fresh) AND public.core_may_see(n.id)
                                      AND m.place IN (SELECT u.place FROM public.core_places_up(public.core_place_now()) u) OFFSET 0) x, public.core_release_setup_names(x.b) s
                           WHERE x.b->>'name' IS DISTINCT FROM pkg),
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
$$;

CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of((SELECT public.core_keeper_now()), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF k IN ('Kind', 'Type') AND EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x AND z.reason = 'retired')
     AND (b ? 'package' OR EXISTS (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = 5))
     AND NOT EXISTS (SELECT 1 FROM public.link l JOIN public.node d ON d.id = l.dst WHERE l.src = x AND l.kind = 5
           AND (public.b2_json(d.body)->>'kind' IS DISTINCT FROM 'Setup' OR NOT public.core_apply_op_written(d.id)))
     AND NOT EXISTS (SELECT 1 FROM (SELECT b->>'package' AS name WHERE b ? 'package'
                                    UNION SELECT public.b2_json(d.body)->>'name' FROM public.link l JOIN public.node d ON d.id = l.dst WHERE l.src = x AND l.kind = 5) p
                      WHERE NOT EXISTS (SELECT 1 FROM public.landed ld WHERE ld.scope = public.core_place_now() AND ld.name = p.name
                                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup))) THEN
    RETURN '{"by": "given up"}';
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = (SELECT public.core_keeper_now())
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM (SELECT public.core_keeper_now()) OR e.caused))
   ORDER BY l.dst LIMIT 1;
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF k = 'Collection' THEN
    SELECT ld.setup INTO s FROM public.landed ld JOIN public.node m ON m.id = ld.setup
     WHERE ld.scope = public.core_place_now() AND ld.name = mgr AND NOT public.b2_json(m.body) ? 'owns'
       AND public.core_apply_op_written(ld.setup) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)
       AND public.core_apply_folder(ld.setup, 'setup') = public.core_apply_folder(x, 'collection')
       AND NOT EXISTS (SELECT 1 FROM public.landed o WHERE o.scope = ld.scope AND o.name <> mgr
                          AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(x, 'collection')
                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup));
  END IF;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'key', 'setup', s) END;
END$$;

CREATE OR REPLACE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record; closed text[] := '{}';
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT unnest(public.core_scopes(NEW.dst)));
  IF NOT public.core_kind_of_all(ext) THEN ext := array_remove(ext, '00000000-0000-0000-0000-000000000001'); END IF;     -- else everyone's kinds held for them before
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = NEW.dst AND h.kind = 'Setup') THEN closed := ARRAY(SELECT DISTINCT lk.kname FROM public.landed_kind lk WHERE lk.frozen); END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5) LOOP
    CONTINUE WHEN closed <> '{}' AND r.id <> NEW.src AND public.b2_json(r.body)->>'kind' = ANY (closed)
              AND NOT EXISTS (SELECT 1 FROM public.core_kind_rules(public.b2_json(r.body)->>'kind', r.id, NEW.dst) lk WHERE NOT lk.frozen);
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body), false, NEW.dst);   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;
