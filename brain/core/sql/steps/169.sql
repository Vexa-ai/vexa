-- What         the change rights a release gives on its package's records are written down as it gives them, in release_right: place,
--              package, record, holder, kind and the number of the link written. The next release of that package at that place takes
--              what stands there and it no longer gives, by that number, whether the record stays, ends or comes back; the package's end
--              takes all of them at that place; a right stays where it is the record's last change right but for the package's own;
--              an erase takes the rows that name what it removes. A right a release gave before this
--              step has no row and stays as it stays today
-- Rows         none is written by the step: one table is made empty, with no policy and no grant
-- Access       changes: a holder a release gave change on one of its package's records loses it when a later release at that place no
--              longer gives it, or the package ends there. A right given by hand, and one at another place, stay, and so does one a
--              release gave and a person then gave by hand (core_release_right_hand, which the API calls, only for one who may change
--              the record). Nobody gains a right; the look lists each such right as lost before the write
-- Way back     169.undo.sql puts the four functions and the class table back as step 168 left them and drops the three new ones and the
--              table; a right already ended stays ended
-- from_sql: 72e0e6d7f5b6bdf3
-- compat_min: 56
SET ROLE core_owner;

CREATE TABLE release_right (
  scope   uuid NOT NULL,                  -- the place the release is in force at
  package text NOT NULL,
  node    uuid NOT NULL,                  -- no key to node: the erase takes a deleted record's rows out itself
  holder  uuid NOT NULL,
  kind    smallint NOT NULL,
  link    bigint NOT NULL,
  PRIMARY KEY (scope, package, node, holder, kind));
CREATE INDEX release_right_node ON release_right (node);
CREATE INDEX release_right_holder ON release_right (holder);
ALTER TABLE release_right ENABLE ROW LEVEL SECURITY;
ALTER TABLE release_right FORCE ROW LEVEL SECURITY;


CREATE OR REPLACE FUNCTION core_release_ungiven(pkg text, recs public.core_release_record[]) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(jsonb_build_object('src', g.holder, 'dst', g.node, 'kind', g.kind) ORDER BY g.node, g.holder), '[]')
    FROM public.release_right g JOIN public.link l ON l.src = g.holder AND l.dst = g.node AND l.kind = g.kind AND l.seq = g.link
   WHERE g.scope = public.core_place_now() AND g.package = pkg
     AND EXISTS (SELECT 1 FROM public.link o WHERE o.dst = g.node AND o.kind = 3 AND o.until IS NULL     -- a record's last change right stays
                    AND NOT EXISTS (SELECT 1 FROM public.release_right m WHERE (m.scope, m.package, m.node, m.holder, m.kind, m.link) = (g.scope, g.package, o.dst, o.src, o.kind, o.seq)))
     AND NOT EXISTS (SELECT 1 FROM unnest(recs) r, jsonb_array_elements(r.grants) x
                      WHERE r.id = g.node AND x->>'holder' = g.holder::text AND (x->>'kind')::smallint = g.kind) $$;

CREATE OR REPLACE FUNCTION core_release_rights_put(pkg text, recs public.core_release_record[], s0 bigint) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.release_right (scope, package, node, holder, kind, link)
  SELECT DISTINCT public.core_place_now(), pkg, l.dst, l.src, l.kind, l.seq
    FROM unnest(recs) r CROSS JOIN LATERAL jsonb_array_elements(r.grants) x
    JOIN public.link l ON l.dst = r.id AND l.src::text = x->>'holder' AND l.kind = (x->>'kind')::smallint
   WHERE l.kind = 3 AND l.seq > s0
  ON CONFLICT ON CONSTRAINT release_right_pkey DO UPDATE SET link = excluded.link;
  DELETE FROM public.release_right r WHERE r.scope = public.core_place_now() AND r.package = pkg
     AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.holder AND l.dst = r.node AND l.kind = r.kind AND l.seq = r.link);
$$;

CREATE OR REPLACE FUNCTION core_release_plan(me uuid, pkg text, ver text, recs public.core_release_record[]) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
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

CREATE OR REPLACE FUNCTION core_release_leaves_with(me uuid, pkg text, ver text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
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
    'beside', '[]'::jsonb, 'dropped', public.core_release_dropped(me, pkg, ver, NULL) || public.core_release_ungiven(pkg, '{}'), 'again', '[]'::jsonb, 'fit', '[]'::jsonb, 'marks', '[]'::jsonb, 'taken', '[]'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_release_do(me uuid, pkg text, ver text, recs public.core_release_record[], p jsonb, source jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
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
    PERFORM public.b2_land_at(public.core_place_now(), (p->>'setup')::uuid, true);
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

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; held uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- the mark first, before any row is locked: a fill holds core_erasing in share mode to the end of its transaction, so the erase
  -- waits for it with empty hands. The mark lets the guards through for this transaction: facts may go, a sum written below is
  -- already in the counter, links end without the caller's rights and a landing goes with one of its ends; and a record may lose its
  -- last change right until the links are deleted
  INSERT INTO public.core_erasing (xid, person, last_change) VALUES (pg_current_xact_id(), me, true);
  -- then the search's locks of the ties that go (search_grant), in one order and before any row is locked: a writer that holds one and
  -- then waits for a row of these records ends first, and two erases at once take them in one order
  t := public.core_erase_set(me);
  PERFORM pg_advisory_xact_lock(20261122, b) FROM unnest(ARRAY(SELECT DISTINCT hashtext(l.src::text || ':' || l.dst::text) & 255 FROM public.link l
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3) ORDER BY 1)) b;
  PERFORM 1 FROM public.node WHERE id = me FOR NO KEY UPDATE;   -- one erase of a person at a time; what refers to the person goes on
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- The records that go are locked by row, in id order, and the set is worked out again under the locks until every record in it was
  -- locked before it was read. A write that adds a link or a fact on one of them waits for this transaction (its foreign key needs the
  -- row) and then finds the record gone. Writes on every other record go on beside.
  held := ARRAY[me]; t := public.core_erase_set(me);
  WHILE NOT t <@ held LOOP
    PERFORM 1 FROM public.node WHERE id = ANY (t) AND id <> ALL (held) ORDER BY id FOR UPDATE;
    held := held || t;
    t := public.core_erase_set(me);
  END LOOP;
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM (SELECT x.by, x.body, x.at FROM public.fact x WHERE x.node = ANY (t) OR x.node = me
                    UNION ALL SELECT r.by, r.said, coalesce(r.ended, r.at) FROM public.run r WHERE r.automation = ANY (t) AND r.said IS NOT NULL
                    UNION ALL SELECT k.by, k.body, k.at FROM public.run_kept k WHERE (k.node = ANY (t) OR k.node = me) AND k.body->>'kind' <> 'run') f
   WHERE f.by <> me;

  -- the nodes that go and are named as the writer of a row that stays: the text goes now, under a change right of the caller's that the
  -- delete of the links takes away again; the row itself is a tombstone
  named := ARRAY(SELECT x FROM unnest(t) x
                  WHERE EXISTS (SELECT 1 FROM public.node o WHERE o.by = x AND o.id <> ALL (t))
                     OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = x AND l.src <> ALL (t || me) AND l.dst <> ALL (t || me))
                     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = x AND f.node <> ALL (t || me)
                                AND (f.source = 'core' OR left(f.source, 5) = 'core:')));
  FOREACH n IN ARRAY named LOOP
    INSERT INTO public.link (src, dst, kind) VALUES (me, n, 3) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
    UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = n;
  END LOOP;

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  -- the search's locks of the ties the set gained under its row locks, in the same order
  PERFORM pg_advisory_xact_lock(20261122, b) FROM unnest(ARRAY(SELECT DISTINCT hashtext(l.src::text || ':' || l.dst::text) & 255 FROM public.link l
     WHERE (l.src = ANY (t) OR l.dst = ANY (t) OR l.src = me OR l.dst = me) AND l.kind IN (2, 3) ORDER BY 1)) b;
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  UPDATE public.core_erasing SET last_change = false WHERE xid = pg_current_xact_id();
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  -- What they wrote on records that stay. A limit is a rule of that record and stays (work/limits.sql). What they used stays counted, as one
  -- sum without the acts, so an erase frees no limit. Each such record says that facts were taken out, so that who keeps a copy reads it again.
  -- None of the three names the person: they stand in the name of "all".
  WITH gone AS (DELETE FROM public.fact f WHERE (f.by = me OR f.by = ANY (t)) AND f.source <> 'core' AND left(f.source, 5) <> 'core:'
                   AND NOT (f.body->>'meter' IS NOT NULL AND f.body ? 'limit') RETURNING f.node, f.body),
       used AS (INSERT INTO public.fact (node, body, source)
                SELECT g.node, jsonb_build_object('meter', g.body->>'meter', 'use', sum((g.body->>'use')::bigint)), 'meter' FROM gone g
                 WHERE g.body->>'meter' IS NOT NULL AND g.body->>'use' IS NOT NULL GROUP BY g.node, g.body->>'meter' HAVING sum((g.body->>'use')::bigint) <> 0),
       told AS (SELECT public.core_erased_rec(g.node, count(*)) AS facts FROM gone g GROUP BY g.node)
  SELECT coalesce(sum(t.facts), 0) INTO nf2 FROM told t;
  UPDATE public.fact SET by = '00000000-0000-0000-0000-000000000001'
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.run_kept WHERE node = ANY (t);     -- an automation's runs, and what is kept of them (work/runs.sql)
  DELETE FROM public.run WHERE automation = ANY (t);
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and at a place that stays, what a release put there and that goes now with its maker
  DELETE FROM public.landed_name n WHERE n.scope = ANY (t) OR n.scope = me
     OR EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = n.scope AND d.name = n.package AND d.setup = ANY (t) AND d.scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.release_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named)) OR holder = me OR scope = ANY (t) OR scope = me;
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  DELETE FROM public.run_due d WHERE d.automation = ANY (t) AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = d.automation);
  DELETE FROM public.consent_used u WHERE u.who = me;

  DELETE FROM public.core_erasing WHERE xid = pg_current_xact_id();

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;

-- the class table gains release_right
CREATE OR REPLACE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('core_erasing', 'work', 'with its transaction'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('release_right', 'now', 'with its record'),   -- the change rights a release gave; a row goes with its link or with the release that no longer gives it
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_fill', 'now', 'never'),
  ('search_doc_due', 'work', 'with its transaction'),  -- written and taken by the transaction that changed the record
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),       -- ends with the next drain; holds a record's id and nothing else of it
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never'),            -- the place of a fill; it holds no record
  ('sight_mark', 'made', 'made again'),        -- an erase makes a record's rows again from the facts it leaves
  ('right_end', 'made', 'made again'),         -- an erase makes a record's rows again from the facts it leaves
  ('clock_place', 'now', 'never'),             -- where the lapse clock stands; it holds no record
  ('rights_fill', 'now', 'never'),             -- the place of a fill; it holds no record
  ('rights_fill_half', 'made', 'made again'),  -- halves read from the facts that wait for their pair, taken once paired
  ('rights_check', 'now', 'never'),            -- the cursor of the compare; it holds no record
  ('link_log', 'made', 'made again'),          -- an erase takes the ends of what it erases; a row with neither goes
  ('link_log_rest', 'made', 'made again'),     -- the piece of link_log for rows no month's piece takes
  ('link_log_fill', 'now', 'never')            -- the place of a fill; it holds no record
  ) t(name, class, ends) $$;

-- A change right given by hand where the same link a release wrote stands already is the hand's from then on: the release's rows for it go,
-- so that no later release takes it back. Only one who may change the record does this, as giving the right asks. -> whether a row went
CREATE FUNCTION core_release_right_hand(h uuid, n uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_may_change(n) THEN RETURN false; END IF;
  DELETE FROM public.release_right r WHERE r.holder = h AND r.node = n AND r.kind = 3;
  RETURN FOUND;
END$$;
GRANT EXECUTE ON FUNCTION core_release_right_hand(uuid, uuid) TO core_app;
