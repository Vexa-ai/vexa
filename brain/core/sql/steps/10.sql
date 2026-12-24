-- deploy/migrations/10.sql · step 9 -> 10: the B2 rule evaluator, core/sql/21-b2-rules.sql, whole (additive: two tables behind row
-- policies, six functions with EXECUTE revoked from PUBLIC, three triggers; older code never reads or writes these, compat_min 1).
-- from_sql: b8d99931eb4ac148
-- compat_min: 1
SET ROLE core_owner;

CREATE TABLE landed (
  scope   uuid NOT NULL,
  name    text NOT NULL,
  setup   uuid NOT NULL,
  version int  NOT NULL,
  by      uuid NOT NULL,
  at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (scope, name)
);
CREATE TABLE landed_kind (
  scope  uuid NOT NULL,
  kname  text NOT NULL,
  fields text[],                -- NULL while frozen
  frozen boolean NOT NULL DEFAULT false,
  setup  uuid NOT NULL,
  PRIMARY KEY (scope, kname)
);
-- read behind the walls: a caller sees a landing only on "all" or on a scope it may see (core_may_see); the triggers below run as
-- core_owner and read every row. No other privilege: callers never write these tables.
CREATE INDEX landed_kind_kname ON landed_kind (kname);
GRANT SELECT ON landed, landed_kind TO core_app;
ALTER TABLE landed ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_kind ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_kind FORCE ROW LEVEL SECURITY;
CREATE POLICY landed_see ON landed FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));
CREATE POLICY landed_kind_see ON landed_kind FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));

CREATE FUNCTION b2_json(t text) RETURNS jsonb LANGUAGE sql IMMUTABLE AS
$$ SELECT CASE WHEN left(ltrim(t), 1) = '{' THEN CASE WHEN pg_input_is_valid(t, 'jsonb') THEN t::jsonb END END $$;   -- cheap test first: a plain-text body is never parsed

-- the versioned shapes the evaluator understands; anything else in a setup is refused at landing
CREATE FUNCTION b2_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

-- one node against the kinds landed above it. ancs: the scopes it sits under (closure kind 5 plus any extra); "all" always.
CREATE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text;
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.landed_kind lk
    WHERE lk.kname = k AND lk.scope IN (
      SELECT '00000000-0000-0000-0000-000000000001'::uuid
      UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = nid AND c.kind = 5
      UNION ALL SELECT unnest(extra))
  LOOP
    IF r.frozen THEN
      RAISE EXCEPTION 'kind % is frozen in a scope this node is in: a newer setup dropped it; items stay readable, not writable', k USING ERRCODE = '23514';
    END IF;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF bad IS NOT NULL THEN
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
  END LOOP;
END$$;

CREATE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}');   -- leaving a frozen kind is an edit too
  END IF;
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}');
  RETURN NULL;
END$$;
CREATE TRIGGER b2_node AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION b2_node();

-- an `in` link: the moved node and everything under it now sit under dst and dst's collections
CREATE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record;
BEGIN
  IF NEW.kind <> 5 OR NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT anc FROM public.closure WHERE node = NEW.dst AND kind = 5);
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5) LOOP
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext);
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_in AFTER INSERT ON link FOR EACH ROW EXECUTE FUNCTION b2_in();

-- landing: scope -110-> setup
CREATE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  SELECT public.b2_json(body) INTO sb FROM public.node WHERE id = NEW.dst;
  nm := sb->>'name';
  v := CASE WHEN jsonb_typeof(sb->'version') = 'number' THEN (sb->>'version')::int END;
  IF sb IS NULL OR sb->>'kind' NOT IN ('Setup', 'Collection') OR nm IS NULL OR v IS NULL THEN
    RAISE EXCEPTION 'only a setup with a name and a numeric version can land' USING ERRCODE = '23514';
  END IF;
  IF NOT public.b2_shape_known(sb->>'shape') THEN
    RAISE EXCEPTION 'unknown shape % on the setup', sb->>'shape' USING ERRCODE = '23514';
  END IF;
  PERFORM pg_advisory_xact_lock(7110);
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
  -- kinds: the older version's become frozen unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL WHERE scope = NEW.src AND setup = prev.setup;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup)
    SELECT NEW.src, b->>'name', ARRAY(SELECT jsonb_array_elements_text(b->'fields')), false, NEW.dst
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = NEW.dst AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup;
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
-- named after link_rights so the right to land is checked first (row triggers fire in name order)
CREATE TRIGGER rules_land BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION b2_land();

-- the functions are the triggers' own: nobody calls them directly (a trigger runs regardless of EXECUTE)
REVOKE EXECUTE ON FUNCTION b2_json(text), b2_shape_known(text), b2_check(uuid, jsonb, uuid[]), b2_node(), b2_in(), b2_land() FROM PUBLIC;
