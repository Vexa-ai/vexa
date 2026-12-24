-- deploy/migrations/78.sql · step 77 -> 78 (core/sql/77-setup-land.sql, 15 Dec 2026): an ended setup does not land, and a setup's end
-- and its landing wait for each other, **NODATA**. The number is provisional: the next free one, renumbered if another step
-- takes it first. b2_land and b2_decl_end re-bodied, same signatures and grants. No table, column, index, trigger or row changes.
-- compat_min 56: code of steps 56-77 lands and ends as before and answers the new refusal (23514) as it answers b2_land's others.
-- Undo: the bodies of 21-b2-rules.sql (b2_land) and 75-setup-end.sql (b2_decl_end). core/tests/99_setup_land.py.
-- from_sql: b4fd0be87a5bd18b
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE sb jsonb; nm text; v int; prev public.landed; d record; db jsonb; lim bigint;
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN OLD;
  END IF;
  IF TG_OP = 'UPDATE' THEN   -- an end date on a landing is taking it back too (the walls already hide 110 from UPDATE: link_upd)
    IF OLD.kind = 110 OR NEW.kind = 110 THEN RAISE EXCEPTION 'a landing is never taken back: land a newer version' USING ERRCODE = '23514'; END IF;
    RETURN NEW;
  END IF;
  IF NEW.kind <> 110 THEN RETURN NEW; END IF;
  IF NOT public.core_may_see(NEW.dst) THEN
    RAISE EXCEPTION 'the caller may not see that setup' USING ERRCODE = '42501';
  END IF;
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst FOR SHARE;   -- step 78: the body as it is once any end or edit still open is over
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
  -- step 78: an ended setup does not land. Its row is held (above): nobody ends it or brings it back until this landing is over
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = NEW.dst) THEN
    RAISE EXCEPTION 'setup % version % is ended: bring it back, then land it', nm, v USING ERRCODE = '23514';
  END IF;
  SELECT * INTO prev FROM public.landed WHERE scope = NEW.src AND name = nm FOR UPDATE;
  IF FOUND AND v <= prev.version THEN
    RAISE EXCEPTION 'forward only: % version % is landed here, version % is not newer', nm, prev.version, v USING ERRCODE = '23514';
  END IF;
  -- what the setup carries: the nodes directly in it
  FOR d IN SELECT n.id, public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src
           WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries (C14)
  PERFORM public.b2_land_decls(NEW.src, NEW.dst, nm);   -- on "all": the declarations it carries (64-declarations.sql, step 54)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5 LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (NEW.src, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || NEW.dst || ' v' || v);
    ELSIF db->>'kind' = 'GlobalDeclaration' AND db->>'key' = 'D-depth' AND NEW.src = '00000000-0000-0000-0000-000000000001' THEN
      UPDATE public.core_setting SET val = (db->>'value')::int WHERE key = 'in_depth';
    END IF;
  END LOOP;
  INSERT INTO public.landed (scope, name, setup, version, by) VALUES (NEW.src, nm, NEW.dst, v, public.core_caller())
    ON CONFLICT (scope, name) DO UPDATE SET setup = EXCLUDED.setup, version = EXCLUDED.version, by = EXCLUDED.by, at = now();
  RETURN NEW;
END$$;

CREATE OR REPLACE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  IF public.b2_landed_all(n) IS NULL THEN RETURN NULL; END IF;          -- step 78: not landed on "all": it declares and holds nothing there
  PERFORM pg_advisory_xact_lock(7110);
  nm := public.b2_landed_all(n);                                        -- read again: a newer version may have landed meanwhile
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on «all»: only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
  ELSIF nm IS NOT NULL THEN
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;
