-- Rules from setups, enforced on every write.
--
-- A group's admin lands a setup on a scope (a group, a collection, or "all") with one link: scope -110-> setup. The setup is a node
-- {"kind":"Setup","name":N,"version":V}, and the nodes filed in it are what it declares. In the same statement the database
--   1  refuses a version that is not newer than the one landed under that name on that scope
--   2  refuses a declaration whose shape it does not know
--   3  copies what the setup carries into landed and landed_kind: a later edit of the setup's nodes changes nothing until a newer
--      version lands
--   4  freezes the kinds the older version declared and the newer one drops: still readable, no longer written
--   5  writes the limit fact of a gate that carries a fixed limit (work/limits.sql)
--   6  on "all", copies its declarations too (packages/declarations.sql)
-- A landing is never ended: history stays as links, and landed names the current version.
--
-- Then on every write a node whose body names a declared kind K must fit K, when K is landed on "all", on any scope the node
-- is in, or on a place above one of those (packages/places.sql). Where a place the caller works in declares K itself, a new node is
-- met with its kinds at the end of the transaction, once it is filed: before that nothing says whose kind it is.
--   Kind/1   lists fields: any other field is refused
--   Kind/2   also types, sizes, values, required fields, the moves of one field, links and the natural key:
--            {"kind":"Kind","name":K,"shape":"Kind/2","mode":"warn"|"refuse",
--             "fields":{F:{"type":T,"max":N,"values":[..],"required":true}},
--             "moves":{"field":F,"start":[..],"to":{S:[from..]},"any":[..]},
--             "links":{"<code>":{"name":N,"to":[kinds]}}, "key":{"field":F,"prefix":P}}
--   refuse   a miss is refused with SQLSTATE 23514 (the API answers 409)
--   warn     a miss writes one shape.warn record on the node, and the write goes on
--
-- What this does not do:
--   · a body that names no kind, or a kind declared nowhere, is not checked
--   · nodes already in a scope are not checked when a setup lands there, unless it lands a Kind/2 in refuse mode
--   · "in a scope" means filed in it (`in`, any depth), not granted to a group
--   · filing a large collection into a scope checks every node under it in one statement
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
  spec   jsonb,                 -- Kind/2's declaration; NULL for Kind/1 and once closed
  mode   text NOT NULL DEFAULT 'refuse' CHECK (mode IN ('warn', 'refuse')),
  PRIMARY KEY (scope, kname)
);
CREATE INDEX landed_kind_kname ON landed_kind (kname);
-- Every Kind and tool name that a Setup of a package landed in a scope ever listed: what a package gave up is known when it keeps one
-- Setup for all its versions. A row counts only while the package's row in landed stands (core_release_taken joins the two)
CREATE TABLE landed_name (
  scope   uuid NOT NULL,
  package text NOT NULL,
  sort    text NOT NULL CHECK (sort IN ('Kind', 'tool')),
  name    text NOT NULL,
  PRIMARY KEY (scope, package, sort, name)
);
CREATE INDEX landed_name_name ON landed_name (sort, name);
-- A caller sees a landing on "all", or on a scope it may see. Callers never write these tables; the functions below run as the owner.
GRANT SELECT ON landed, landed_kind, landed_name TO core_app;
ALTER TABLE landed ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_kind ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_kind FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_name ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_name FORCE ROW LEVEL SECURITY;
CREATE POLICY landed_see ON landed FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));
CREATE POLICY landed_kind_see ON landed_kind FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));
CREATE POLICY landed_name_see ON landed_name FOR SELECT
  USING (scope = '00000000-0000-0000-0000-000000000001' OR public.core_may_see(scope));

-- ---- Does a body fit its kind
-- The shapes a setup may carry; anything else is refused at landing.
CREATE FUNCTION b2_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Kind/2','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

-- What is wrong with a Kind/2 itself, read at landing; NULL when nothing.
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
    WHEN b ? 'other_links' AND b->'other_links' <> '"free"' THEN 'other_links is free, or not there'
  END $$;

-- What one body misses against one Kind/2, as a list of type:F, max:F, value:F, required:F, move:F. old: the body before an edit, else NULL.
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

-- The natural key: a kind that declares key {field, prefix} is made at the key prefix || value, so its id is that key's id (core.key, set
-- by core_node_key and core_node_space_key around the insert; read once the insert is over, the id says it alone). An edit of the field
-- needs the new key aliased to the node first.
CREATE FUNCTION b2_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
SET search_path = pg_catalog, pg_temp AS $$
DECLARE want text; s jsonb;
BEGIN
  IF k IS NULL OR jsonb_typeof(b->(k->>'field')) IS DISTINCT FROM 'string' THEN RETURN '{}'; END IF;
  want := coalesce(k->>'prefix', '') || (b->>(k->>'field'));
  IF length(want) NOT BETWEEN 1 AND 200 THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;   -- no key is longer
  IF old IS NULL THEN
    s := nullif(current_setting('core.key', true), '')::jsonb;
    IF s IS NULL THEN
      IF nid <> public.core_key_id_of(public.core_caller(), want) AND NOT EXISTS (
           SELECT 1 FROM (SELECT unnest(public.core_scopes(nid)) AS id UNION SELECT c.anc FROM public.closure c WHERE c.node = public.core_caller() AND c.kind = 1) x
            WHERE nid = public.core_space_key_id(x.id, want)) THEN
        RETURN ARRAY['key:' || (k->>'field')];
      END IF;
      RETURN '{}';
    END IF;
    IF s->>'key' IS DISTINCT FROM want THEN RETURN ARRAY['key:' || (k->>'field')]; END IF;
    IF nid IS DISTINCT FROM (CASE WHEN s ? 'space' THEN public.core_space_key_id((s->>'space')::uuid, want)
                                  ELSE public.core_key_id_of(public.core_caller(), want) END) THEN
      RETURN ARRAY['key:' || (k->>'field')];
    END IF;
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT (CASE WHEN public.core_pkg_rows()
      THEN EXISTS (SELECT 1 FROM public.node_key x WHERE x.key = want AND x.node = nid AND x.how = 3)
      ELSE EXISTS (SELECT 1 FROM public.fact f WHERE f.node = nid AND f.source = 'core' AND f.body->>'op' = 'key.alias' AND f.body->>'key' = want) END) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

-- One node against the kinds landed above it. ancs: the scopes it sits under, "all" always among them. old: the body before an edit, else
-- NULL. leaving: ask only whether the old kind is closed, for an edit that moves away from it. going: what it is being filed in, extra its scopes.
CREATE FUNCTION b2_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false, going uuid DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; bad text; v text[];
BEGIN
  IF b IS NULL THEN RETURN; END IF;
  k := b->>'kind';
  IF k IS NULL THEN RETURN; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k) THEN RETURN; END IF;   -- a kind landed nowhere: one index probe, no closure walk
  FOR r IN
    SELECT lk.* FROM public.core_kind_rules(k, nid, going) lk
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
    -- Relation names and retired properties are write-protected even in warn mode.
    -- In warn mode only, legacy values may remain unchanged inside their old scope.
    -- Strict landing and strict edits still require all undeclared properties removed.
    -- b2_in visits every descendant before link_closure_iud adds the new paths.
    -- On entry the old body equals b, but its values are new to the destination.
    -- Existing paths and the implicit global scope are already covered.
    IF jsonb_typeof(r.spec #> '{base,reserved_fields}') = 'array' AND EXISTS (
      SELECT 1 FROM jsonb_object_keys(b) AS prop(field_name)
      WHERE (r.spec #> '{base,reserved_fields}') ? field_name
        AND (old IS NULL OR old->>'kind' IS DISTINCT FROM k
             OR b->field_name IS DISTINCT FROM old->field_name
             OR (r.scope = ANY(extra)
                 AND r.scope <> '00000000-0000-0000-0000-000000000001'::uuid
                 AND NOT EXISTS (SELECT 1 FROM public.closure c
                                 WHERE c.node = nid AND c.kind = 5 AND c.anc = r.scope)))
    ) THEN
      RAISE EXCEPTION 'kind %: cannot write a reserved property', k USING ERRCODE = '23514';
    END IF;
    v := ARRAY(SELECT 'field:' || f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields))
         || public.b2_shape(b, r.spec, old) || public.b2_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

CREATE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  IF TG_OP = 'INSERT' AND public.core_kind_waits(NEW.body) THEN INSERT INTO public.core_waits (node) VALUES (NEW.id) ON CONFLICT DO NOTHING; RETURN NULL; END IF;     -- b2_node_filed asks
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;
CREATE TRIGGER b2_node AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION b2_node();

-- A new node that waited for its filing, as it is at the end of the transaction that made it.
CREATE FUNCTION b2_node_filed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.b2_check(n.id, public.b2_json(n.body), '{}') FROM public.node n WHERE n.id = NEW.node;
  DELETE FROM public.core_waits w WHERE w.node = NEW.node;
  RETURN NULL;
END$$;

-- An `in` link: the node and everything under it now sit under dst and dst's collections. A collection goes into each new setup of its package with
-- all that lies in it: this files none of those records anew, so one whose kind no setup carries now does not hold it up; the landing asks what it carries.
-- And what lies in it is asked nothing at all when the setup brings no kinds that did not hold for it before: core_kind_near reads a way up from the
-- maker of each collection, so a setup of the collection's own maker, filed in none but that maker's, adds a way with the same end.
CREATE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record; closed text[] := '{}'; alone boolean := false;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.b2_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
  IF NEW.kind <> 5 THEN RETURN NULL; END IF;
  ext := ARRAY(SELECT NEW.dst UNION SELECT unnest(public.core_scopes(NEW.dst)));
  IF NOT public.core_kind_of_all(ext) THEN ext := array_remove(ext, '00000000-0000-0000-0000-000000000001'); END IF;     -- else everyone's kinds held for them before
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE scope = ANY (ext)) THEN RETURN NULL; END IF;
  IF EXISTS (SELECT 1 FROM public.record_head h WHERE h.node = NEW.dst AND h.kind = 'Setup') THEN
    alone := NOT EXISTS (SELECT 1 FROM (SELECT NEW.src AS id UNION SELECT NEW.dst UNION SELECT c.anc FROM public.closure c WHERE c.node = NEW.dst AND c.kind = 5) w
      WHERE NOT EXISTS (SELECT 1 FROM public.core_creator c JOIN public.core_creator s ON s.holder = c.holder WHERE c.node = w.id AND s.node = NEW.src)
         OR EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = w.id) OR EXISTS (SELECT 1 FROM public.closure g WHERE g.node = w.id AND g.kind = 1));
    IF NOT alone THEN closed := ARRAY(SELECT DISTINCT lk.kname FROM public.landed_kind lk WHERE lk.frozen); END IF;
  END IF;
  FOR r IN SELECT n.id, n.body FROM public.node n
           WHERE n.id = NEW.src OR (NOT alone AND n.id IN (SELECT c.node FROM public.closure c WHERE c.anc = NEW.src AND c.kind = 5)) LOOP
    CONTINUE WHEN closed <> '{}' AND r.id <> NEW.src AND public.b2_json(r.body)->>'kind' = ANY (closed)
              AND NOT EXISTS (SELECT 1 FROM public.core_kind_rules(public.b2_json(r.body)->>'kind', r.id, NEW.dst) lk WHERE NOT lk.frozen);
    PERFORM public.b2_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body), false, NEW.dst);   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_in AFTER INSERT ON link FOR EACH ROW EXECUTE FUNCTION b2_in();

-- A declared link (code 100 or more, but 110): the source's Kind/2 lists the code, and the target's kind is one it names. A Kind/2 whose
-- other_links are free leaves alone the codes it does not list.
CREATE FUNCTION b2_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; dk text; r record; l jsonb;
BEGIN
  SELECT public.b2_json(n.body)->>'kind' INTO k FROM public.node n WHERE n.id = s;
  IF k IS NULL OR NOT EXISTS (SELECT 1 FROM public.landed_kind WHERE kname = k AND spec ? 'links') THEN RETURN; END IF;
  SELECT public.b2_json(n.body)->>'kind' INTO dk FROM public.node n WHERE n.id = d;
  FOR r IN SELECT lk.* FROM public.core_kind_rules(k, s) lk WHERE lk.spec ? 'links' LOOP
    l := r.spec->'links'->(code::text);
    CONTINUE WHEN l IS NULL AND r.spec->>'other_links' = 'free';
    CONTINUE WHEN l IS NOT NULL AND (NOT l ? 'to' OR coalesce(l->'to' @> to_jsonb(dk), false));
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: link % to a % is not declared for it in a scope this node is in', k, code, coalesce(dk, 'node')
        USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

-- ---- The warning of a kind in warn mode
-- One record on the node that missed, only when what it misses differs from the newest warning of that setup on that node.
-- the record itself. core_rec writes it (fact_source_guard), so this only inserts, and only core_owner may call it
CREATE FUNCTION core_shape_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    VALUES (nid, jsonb_build_object('op', 'shape.warn', 'setup', setup, 'kind', k, 'what', to_jsonb(what)), 'core')
$$;

-- The newest warning is read here, as core_owner: core_rec may add a fact, not read one.
CREATE FUNCTION b2_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;

-- ---- Landing
-- The name under which setup n is the current landing on "all"; NULL when it is not.
CREATE FUNCTION b2_landed_all(n uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.name FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = n
$$;

-- What a setup files and still holds: its live filings of records that have not ended.
CREATE FUNCTION b2_filed(st uuid) RETURNS TABLE (id uuid, b jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.b2_json(n.body) FROM public.link l JOIN public.node n ON n.id = l.src
   WHERE l.dst = st AND l.kind = 5 AND (l.until IS NULL OR l.until > now()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n.id) $$;

-- What a landing does with the kinds a setup carries (b2_land calls it under lock 7110): one setup a kind on a scope; the older setup's
-- kinds closed unless carried again; the Kind/2 copied with its mode; one name a link code. Mode refuse lands only on a scope where every
-- node of the kind passes; its refusal counts and names only what the caller may see.
CREATE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
BEGIN
  FOR d IN SELECT f.b FROM public.b2_filed(st) f LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'Kind' OR d.b->>'shape' IS DISTINCT FROM 'Kind/2';
    bad := public.b2_kind_bad(d.b);
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'Kind/2 % in setup %: %', d.b->>'name', nm, bad USING ERRCODE = '23514'; END IF;
  END LOOP;
  SELECT x.b->>'name' AS kname, o.name AS other INTO d
    FROM public.b2_filed(st) x,
         public.landed_kind lk, public.landed o
    WHERE x.b->>'kind' = 'Kind' AND lk.scope = sc AND lk.kname = x.b->>'name' AND lk.fields IS NOT NULL
      AND o.scope = sc AND o.setup = lk.setup AND o.name <> nm
    LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'kind % is declared on this scope by setup %: one setup a kind', d.kname, d.other USING ERRCODE = '23514';
  END IF;
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again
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
    FROM public.b2_filed(st) x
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
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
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
     AND (cardinality(public.b2_shape(x.b, lk.spec, x.b)) > 0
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
CREATE FUNCTION b2_land_at(sc uuid, st uuid, again boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  IF NOT public.b2_shape_known(sb->>'shape') THEN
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
  FOR d IN SELECT f.id, f.b FROM public.b2_filed(st) f LOOP
    IF NOT public.b2_shape_known(d.b->>'shape') THEN
      RAISE EXCEPTION 'unknown shape % in setup %', d.b->>'shape', nm USING ERRCODE = '23514';
    END IF;
  END LOOP;
  PERFORM public.b2_land_kinds(sc, st, prev.setup, nm);   -- the kinds it carries
  PERFORM public.b2_land_decls(sc, st, nm);   -- on "all": the declarations it carries (packages/declarations.sql)
  -- gates with a fixed limit, and global's depth
  FOR db IN SELECT f.b FROM public.b2_filed(st) f LOOP
    IF db->>'kind' = 'Gate' AND jsonb_typeof(db->'limit') = 'number' AND db->>'meter' IS NOT NULL THEN
      INSERT INTO public.fact (node, body, source)
        VALUES (sc, jsonb_build_object('meter', db->>'meter', 'limit', (db->>'limit')::bigint), 'landed:' || st || ' v' || v);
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

CREATE FUNCTION b2_land() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
  IF NEW.kind = 110 THEN PERFORM public.b2_land_at(NEW.src, NEW.dst, false); END IF;
  RETURN NEW;
END$$;
-- named after link_rights so the right to land is checked first (row triggers fire in name order)
CREATE TRIGGER rules_land BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION b2_land();
