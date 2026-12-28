-- Landing: a setup linked to a scope (scope -110-> setup) puts its kinds in force there. The rules the kinds then enforce: packages/kinds.sql.
SET ROLE core_owner;

-- The name under which setup n is the current landing on "all"; NULL when it is not.
CREATE FUNCTION core_landed_all(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.name FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = n
$$;

-- What a setup files and still holds: its live filings of records that have not ended. Each record is read by its key, so the plan made
-- once for every setup never walks all records to meet a few.
CREATE FUNCTION core_land_filed(st uuid) RETURNS TABLE (id uuid, b jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.src, public.b2_json((SELECT n.body FROM public.node n WHERE n.id = l.src)) FROM public.link l
   WHERE l.dst = st AND l.kind = 5 AND (l.until IS NULL OR l.until > now()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = l.src) $$;

-- What a landing does with the kinds a setup carries (core_land calls it under lock 7110): one setup a kind on a scope; the older setup's
-- kinds closed unless carried again; the Kind/2 copied with its mode; one name a link code. Mode refuse lands only on a scope where every
-- node of the kind passes; its refusal counts and names only what the caller may see.
CREATE FUNCTION core_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT f.b FROM public.core_land_filed(st) f LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.core_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM public.core_land_filed(st) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (core_kind_check, core_kind_in), so its records are not read again
  SELECT jsonb_object_agg(lk.kname, jsonb_build_object('spec', lk.spec, 'mode', lk.mode, 'frozen', lk.frozen)) INTO prev
    FROM public.landed_kind lk WHERE lk.scope = sc;
  -- kinds: the older setup's stay read-only unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM public.core_land_filed(st) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND public.core_place_of(lo.scope) IN (SELECT u.place FROM public.core_places_up(public.core_place_of(sc)) u) AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters: only their records are read, as
  -- a record is met only with its kind's fields here (core_kind_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- the records of those kinds, found by their heads and read once, whatever the number of kinds: each body is parsed once (OFFSET 0 keeps
  -- the parse inside the read) and met with the kinds by name; the first kind by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.record_head h WHERE h.kind = ANY (todo)) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND public.core_kind_reaches(sc, lk.kname, x.id)
     AND (cardinality(public.core_kind_shape(x.b, lk.spec, x.b)) > 0
          OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f
                      WHERE f NOT IN ('kind', 'shape') AND NOT (lk.spec->'fields') ? f))
   GROUP BY lk.kname ORDER BY lk.kname LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind %: nodes in this scope miss it (% you may see: %); land it in warn mode until none do', d.kname, d.vis,
      coalesce(d.ids, '{}')
      USING ERRCODE = '23514';
  END IF;
END$$;

-- A landing: the setup st at scope sc, by its body's version. The setup is read under a lock on its row, so its end and its landing wait for
-- each other: an ended setup does not land. again: the setup in force there lands once more under the same link, a version that is not
-- older (the same version only when it comes back after an end).
CREATE FUNCTION core_land_at(sc uuid, st uuid, again boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb;
BEGIN
  IF NOT public.core_may_see(st) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = st FOR SHARE;   -- the body as it is once any end or edit still open is over
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.core_kind_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  -- an ended setup does not land. Its row is held (above): nobody ends it or brings it back until this landing is over
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = st) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = sc AND name = nm FOR UPDATE;
  IF again AND prev.setup IS DISTINCT FROM st THEN
    RAISE EXCEPTION 'setup % is not the one in force here: land it with a link', nm USING ERRCODE = '23514';
  END IF;
  IF FOUND AND (v < prev.version OR v = prev.version AND NOT again) THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT f.id, f.b FROM public.core_land_filed(st) f LOOP
    IF NOT public.core_kind_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.core_land_kinds(sc, st, prev.setup, nm);   -- the kinds it carries
  PERFORM public.b2_land_decls(sc, st, nm);   -- on "all": the declarations it carries (packages/declarations.sql)
  -- gates with a fixed limit: the meter's own row on the scope (work/limits.sql), never a fact; and global's depth
  FOR db IN SELECT f.b FROM public.core_land_filed(st) f LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.meter (node, key, lim) VALUES (sc, db->>'meter', (db->>'limit')::bigint)
        ON CONFLICT (node, key) DO UPDATE SET lim = EXCLUDED.lim;
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND sc = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (sc, nm, st, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  INSERT INTO public.landed_name (scope, package, sort, name)
    SELECT sc, nm, s.sort, s.name FROM public.core_release_setup_names(sb) s WHERE sb->>'kind' = 'Setup'
    ON CONFLICT DO NOTHING;
END$$;

CREATE FUNCTION core_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN   -- but by the erase of one of its ends
    IF OLD.kind = 110 AND NOT EXISTS (SELECT 1 FROM public.core_erasing e WHERE e.xid = pg_current_xact_id()) THEN
      RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind = 110 THEN PERFORM public.core_land_at(NEW.src, NEW.dst, false); END IF;
  RETURN NEW;
END$$;
-- named after link_rights so the right to land is checked first (row triggers fire in name order)
CREATE TRIGGER rules_land BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION core_land();
