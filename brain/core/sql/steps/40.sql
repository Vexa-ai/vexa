-- deploy/migrations/40.sql · step 39 -> 40 (core/sql files 21 and 52, C14): Kind/2 declarations
-- with warn or refuse, link shapes and the natural key. Two columns on landed_kind (NULL and refuse for what is there), five new
-- functions in 21, b2_check replaced (two arguments with defaults), b2_shape_known, b2_node, b2_in and b2_land replaced, the warn
-- writer of 52 with its index and its hand-over to core_rec. Older code calls none of these: a write passes the same checks until
-- a Kind/2 is landed. Undo: land setups without Kind/2; the columns and functions stay unused.
-- from_sql: fac99dcff2dbd47f
-- compat_min: 19
SET ROLE core_owner;

ALTER TABLE landed_kind ADD COLUMN spec jsonb, ADD COLUMN mode text NOT NULL DEFAULT 'refuse' CHECK (mode IN ('warn', 'refuse'));
DROP FUNCTION b2_check(uuid, jsonb, uuid[]);

CREATE OR REPLACE FUNCTION b2_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Kind/2','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

CREATE FUNCTION b2_kind_bad(b jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN coalesce(jsonb_typeof(b->'fields'), '') <> 'object' THEN 'fields is an object'
    WHEN coalesce(b->>'mode', 'warn') NOT IN ('warn', 'refuse') THEN 'mode is warn or refuse'
    WHEN EXISTS (SELECT 1 FROM jsonb_each(b->'fields') s(f, d) WHERE coalesce(jsonb_typeof(d), '') <> 'object'
                 OR coalesce(d->>'type', 'any') NOT IN ('any', 'string', 'number', 'boolean', 'object', 'array')
                 OR coalesce(jsonb_typeof(d->'max'), 'number') <> 'number'
                 OR coalesce(jsonb_typeof(d->'values'), 'array') <> 'array') THEN 'a field is {type, max, values, required}'
    WHEN b ? 'moves' AND NOT (b->'fields') ? coalesce(b->'moves'->>'field', '') THEN 'moves names a declared field'
    WHEN b ? 'key' AND NOT (b->'fields') ? coalesce(b->'key'->>'field', '') THEN 'key names a declared field'
    WHEN EXISTS (SELECT 1 FROM jsonb_each(coalesce(b->'links', '{}')) x
                 WHERE x.key !~ '^[1-9][0-9]{2}$' OR x.key = '110' OR x.value->>'name' IS NULL) THEN 'links are codes 100-999 but 110, each named'
  END $$;

CREATE FUNCTION b2_shape(b jsonb, spec jsonb, old jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
  SELECT coalesce(array_agg(x ORDER BY x), '{}') FROM (
    SELECT 'type:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) <> 'null' AND coalesce(d->>'type', 'any') NOT IN ('any', jsonb_typeof(b->f))
    UNION ALL SELECT 'max:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) = 'string' AND jsonb_typeof(d->'max') = 'number' AND length(b->>f) > (d->>'max')::numeric
    UNION ALL SELECT 'value:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE jsonb_typeof(b->f) <> 'null' AND jsonb_typeof(d->'values') = 'array'
        AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(d->'values') e(v) WHERE e.v = b->f)   -- equal, not contained
    UNION ALL SELECT 'required:' || f FROM jsonb_each(spec->'fields') s(f, d)
      WHERE d->'required' = 'true' AND coalesce(jsonb_typeof(b->f), 'null') = 'null'
    UNION ALL SELECT 'move:' || (m->>'field') FROM (SELECT spec->'moves' AS m) y
      WHERE jsonb_typeof(m) = 'object' AND jsonb_typeof(b->(m->>'field')) <> 'null' AND NOT CASE
        WHEN coalesce(jsonb_typeof(old->(m->>'field')), 'null') = 'null'      -- made, or the field set for the first time
          THEN m->'start' IS NULL OR m->'start' @> jsonb_build_array(b->(m->>'field'))
        WHEN old->(m->>'field') = b->(m->>'field') THEN true
        ELSE coalesce(m->'any' @> jsonb_build_array(b->(m->>'field')), false)
          OR coalesce(m->'to'->(b->>(m->>'field')) @> jsonb_build_array(old->(m->>'field')), false) END
  ) v(x) $$;

CREATE FUNCTION b2_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE want text; s jsonb;
BEGIN
  IF k IS NULL OR jsonb_typeof(b->(k->>'field')) IS DISTINCT FROM 'string' THEN RETURN '{}'; END IF;
  want := coalesce(k->>'prefix', '') || (b->>(k->>'field'));
  IF length(want) NOT BETWEEN 1 AND 200 THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;   -- no key is longer (C4, 37)
  IF old IS NULL THEN
    s := nullif(current_setting('core.key', true), '')::jsonb;
    IF s->>'key' IS DISTINCT FROM want THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;
    IF nid IS DISTINCT FROM (CASE WHEN s ? 'space' THEN public.core_space_key_id((s->>'space')::uuid, want)
                                  ELSE public.core_key_id_of(public.core_caller(), want) END) THEN
      RETURN ARRAY['key:' || (k->>'field')];
    END IF;
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT EXISTS (
      SELECT 1 FROM public.fact f WHERE f.node = nid AND f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = want) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

CREATE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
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
    CONTINUE WHEN leaving;
    SELECT string_agg(f, ', ') INTO bad FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields);
    IF r.spec IS NULL AND bad IS NOT NULL THEN                       -- Kind/1: refused, word for word as before
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, bad USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

CREATE OR REPLACE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT anc FROM public.closure WHERE node = NEW.dst AND kind = 5);
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5) LOOP
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body));   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;

CREATE FUNCTION b2_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; dk text; r record; l jsonb;
BEGIN
  SELECT public.b2_json(n.body)->>'kind' INTO k FROM public.node n WHERE n.id = s;
  IF k IS NULL OR NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k AND spec ? 'links') THEN RETURN; END IF;
  SELECT public.b2_json(n.body)->>'kind' INTO dk FROM public.node n WHERE n.id = d;
  FOR r IN SELECT lk.* FROM public.landed_kind lk
           WHERE lk.kname = k AND lk.spec ? 'links' AND lk.scope IN (
             SELECT '00000000-0000-0000-0000-000000000001'::uuid
             UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = s AND c.kind = 5) LOOP
    l := r.spec->'links'->(code::text);
    CONTINUE WHEN l IS NOT NULL AND (NOT l ? 'to' OR coalesce(l->'to' @> to_jsonb(dk), false));
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: link % to a % is not declared for it in a scope this node is in', k, code, coalesce(dk, 'node')
        USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

CREATE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; cnt bigint; ids uuid[];
BEGIN
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n
           WHERE n.id = l.src AND l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM (SELECT public.b2_json(n.body) AS b FROM public.link l, public.node n WHERE n.id = l.src AND l.dst = st AND l.kind = 5) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- kinds: the older version's become frozen unless the newer one carries them again
  UPDATE public.landed_kind SET frozen = true, fields = NULL, spec = NULL WHERE scope = sc AND setup = was;
  INSERT INTO public.landed_kind (scope, kname, fields, frozen, setup, spec, mode)
    SELECT sc, b->>'name',
           CASE WHEN b->>'shape' = 'Kind/2' THEN ARRAY(SELECT jsonb_object_keys(b->'fields'))
                ELSE ARRAY(SELECT jsonb_array_elements_text(b->'fields')) END,
           false, st,
           CASE WHEN b->>'shape' = 'Kind/2' THEN b - 'kind' - 'name' - 'shape' - 'mode' END,
           CASE WHEN b->>'shape' = 'Kind/2' THEN coalesce(b->>'mode', 'warn') ELSE 'refuse' END
    FROM (SELECT public.b2_json(n.body) b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5) x
    WHERE b->>'kind' = 'Kind' AND b->>'name' IS NOT NULL
  ON CONFLICT (scope, kname) DO UPDATE SET fields = EXCLUDED.fields, frozen = false, setup = EXCLUDED.setup,
                                           spec = EXCLUDED.spec, mode = EXCLUDED.mode;
  SELECT a.key AS code, a.value->>'name' AS name, o.value->>'name' AS other INTO d
    FROM public.landed_kind la, jsonb_each(la.spec->'links') a, public.landed_kind lo, jsonb_each(lo.spec->'links') o
    WHERE la.setup = st AND la.spec ? 'links' AND lo.spec ? 'links' AND o.key = a.key AND o.value->>'name' IS DISTINCT FROM a.value->>'name'
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'link % is named % here and % in a landed setup: one name a code', d.code, d.name, d.other USING ERRCODE = '23514';
  END IF;
  FOR d IN SELECT lk.kname, lk.spec FROM public.landed_kind lk
           WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL LOOP
    SELECT count(*), (array_agg(n.id ORDER BY n.id))[1:5] INTO cnt, ids FROM public.node n
      WHERE public.b2_json(n.body)->>'kind' = d.kname
        AND (sc = '00000000-0000-0000-0000-000000000001'
             OR n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
        AND (cardinality(public.b2_shape(public.b2_json(n.body), d.spec, public.b2_json(n.body))) > 0
             OR EXISTS (SELECT 1 FROM jsonb_object_keys(public.b2_json(n.body)) f
                        WHERE f NOT IN ('kind', 'shape') AND NOT (d.spec->'fields') ? f));
    IF cnt > 0 THEN
      RAISE EXCEPTION 'kind %: % nodes in this scope miss it (first: %); land it in warn mode until none do', d.kname, cnt, ids
        USING ERRCODE = '23514';
    END IF;
  END LOOP;
END$$;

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
  PERFORM public.b2_land_kinds(NEW.src, NEW.dst, prev.setup, nm);   -- the kinds it carries (C14)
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

REVOKE EXECUTE ON FUNCTION b2_json(text), b2_shape_known(text), b2_check(uuid, jsonb, uuid[], jsonb, boolean), b2_node(), b2_in(),
  b2_land(), b2_kind_bad(jsonb), b2_shape(jsonb, jsonb, jsonb), b2_key(uuid, jsonb, jsonb, jsonb), b2_link(uuid, uuid, int),
  b2_land_kinds(uuid, uuid, uuid, text) FROM PUBLIC;
RESET ROLE;

-- core/sql/52-shape-warn.sql from its SET ROLE, less its BEGIN and COMMIT
SET ROLE core_owner;

-- the record itself. core_rec writes it (fact_source_guard), so this only inserts, and only core_owner may call it
CREATE FUNCTION core_shape_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    VALUES (nid, jsonb_build_object('op', 'shape.warn', 'setup', setup, 'kind', k, 'what', to_jsonb(what)), 'core')
$$;

-- the newest warn is read here, as core_owner: core_rec may insert into fact, not read it (07-record.sql:47)
CREATE FUNCTION b2_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;
-- warns per setup and node, newest first: the read above, and whoever counts what a refuse would refuse
CREATE INDEX fact_shape_warn ON fact ((body->>'setup'), node, id) WHERE body->>'op' = 'shape.warn';
REVOKE EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]), b2_warn(uuid, uuid, text, text[]) FROM PUBLIC;
RESET ROLE;

-- core_shape_warn inserts `core` records, so core_rec owns it: the hand-over of 07-record.sql (L70-85), in its own block here
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_shape_warn(uuid, uuid, text, text[]) OWNER TO core_rec;
-- b2_warn runs as core_owner and calls it: its EXECUTE for core_owner is granted after the owner change, as core_rec (an owner change
-- moves the old owner's grants to the new owner)
SET LOCAL ROLE core_rec;
GRANT EXECUTE ON FUNCTION core_shape_warn(uuid, uuid, text, text[]) TO core_owner;
SET LOCAL ROLE core_owner;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
