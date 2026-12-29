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
CREATE FUNCTION core_kind_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Kind/2','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

-- What is wrong with a Kind/2 itself, read at landing; NULL when nothing.
CREATE FUNCTION core_kind_bad(b jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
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
CREATE FUNCTION core_kind_shape(b jsonb, spec jsonb, old jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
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
CREATE FUNCTION core_kind_key(nid uuid, b jsonb, old jsonb, k jsonb) RETURNS text[] LANGUAGE plpgsql STABLE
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
  ELSIF old->(k->>'field') IS DISTINCT FROM b->(k->>'field') AND NOT EXISTS (SELECT 1 FROM public.node_key x WHERE x.key = want AND x.node = nid AND x.how = 3) THEN
    RETURN ARRAY['key:' || (k->>'field')];
  END IF;
  RETURN '{}';
END$$;

-- One node against the kinds landed above it. ancs: the scopes it sits under, "all" always among them. old: the body before an edit, else
-- NULL. leaving: ask only whether the old kind is closed, for an edit that moves away from it. going: what it is being filed in, extra its scopes.
CREATE FUNCTION core_kind_check(nid uuid, b jsonb, extra uuid[], old jsonb DEFAULT NULL, leaving boolean DEFAULT false, going uuid DEFAULT NULL) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE k text; r record; undeclared text[]; v text[];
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
    undeclared := ARRAY(SELECT f FROM jsonb_object_keys(b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (r.fields));
    IF r.spec IS NULL AND cardinality(undeclared) > 0 THEN           -- a kind with no shape: an undeclared field is refused
      RAISE EXCEPTION 'kind %: fields not declared for it in a scope this node is in: %', k, array_to_string(undeclared, ', ') USING ERRCODE = '23514';
    END IF;
    CONTINUE WHEN r.spec IS NULL;
    -- A reserved field (a relation's name, a retired property) is refused in warn mode too.
    IF jsonb_typeof(r.spec #> '{base,reserved_fields}') = 'array' AND EXISTS (
      SELECT 1 FROM jsonb_object_keys(b) AS prop(field_name)
      WHERE (r.spec #> '{base,reserved_fields}') ? field_name
        AND (old IS NULL OR old->>'kind' IS DISTINCT FROM k
             OR b->field_name IS DISTINCT FROM old->field_name
             OR (r.scope = ANY(extra)
                 AND r.scope <> public.core_all()
                 AND NOT EXISTS (SELECT 1 FROM public.closure c
                                 WHERE c.node = nid AND c.kind = 5 AND c.anc = r.scope)))
    ) THEN
      RAISE EXCEPTION 'kind %: cannot write a reserved property', k USING ERRCODE = '23514';
    END IF;
    v := ARRAY(SELECT 'field:' || f FROM unnest(undeclared) f)
         || public.core_kind_shape(b, r.spec, old) || public.core_kind_key(nid, b, old, r.spec->'key');
    CONTINUE WHEN cardinality(v) = 0;
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: shape not met in a scope this node is in: %', k, array_to_string(v, ', ') USING ERRCODE = '23514';
    END IF;
    PERFORM public.core_kind_warn(nid, r.setup, k, v);
  END LOOP;
END$$;

CREATE FUNCTION core_kind_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.core_kind_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  IF TG_OP = 'INSERT' AND public.core_kind_waits(NEW.body) THEN INSERT INTO public.core_waits (node) VALUES (NEW.id) ON CONFLICT DO NOTHING; RETURN NULL; END IF;     -- core_kind_node_filed asks
  PERFORM public.core_kind_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;
CREATE TRIGGER core_kind_node AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION core_kind_node();

-- A new node that waited for its filing, as it is at the end of the transaction that made it.
CREATE FUNCTION core_kind_node_filed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_kind_check(n.id, public.b2_json(n.body), '{}') FROM public.node n WHERE n.id = NEW.node;
  DELETE FROM public.core_waits w WHERE w.node = NEW.node;
  RETURN NULL;
END$$;

-- An `in` link: the node and everything under it now sit under dst and dst's collections. A collection goes into each new setup of its package with
-- all that lies in it: this files none of those records anew, so one whose kind no setup carries now does not hold it up; the landing asks what it carries.
-- And what lies in it is asked nothing at all when the setup brings no kinds that did not hold for it before: core_kind_near reads a way up from the
-- maker of each collection, so a setup of the collection's own maker, filed in none but that maker's, adds a way with the same end.
CREATE FUNCTION core_kind_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ext uuid[]; r record; closed text[] := '{}'; alone boolean := false;
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;
  IF NEW.kind BETWEEN 100 AND 999 AND NEW.kind <> 110 THEN PERFORM public.core_kind_link(NEW.src, NEW.dst, NEW.kind); RETURN NULL; END IF;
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
           WHERE n.id = NEW.src OR (NOT alone AND n.id IN (SELECT c.node FROM public.closure c JOIN public.record_head h ON h.node = c.node   -- under it, of a kind declared there
                                                             WHERE c.anc = NEW.src AND c.kind = 5 AND h.kind IN (SELECT lk.kname FROM public.landed_kind lk WHERE lk.scope = ANY (ext)))) LOOP
    CONTINUE WHEN closed <> '{}' AND r.id <> NEW.src AND public.b2_json(r.body)->>'kind' = ANY (closed)
              AND NOT EXISTS (SELECT 1 FROM public.core_kind_rules(public.b2_json(r.body)->>'kind', r.id, NEW.dst) lk WHERE NOT lk.frozen);
    PERFORM public.core_kind_check(r.id, public.b2_json(r.body), ext, public.b2_json(r.body), false, NEW.dst);   -- going into a scope edits no field
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER core_kind_in AFTER INSERT ON link FOR EACH ROW EXECUTE FUNCTION core_kind_in();

-- A declared link (code 100 or more, but 110): the source's Kind/2 lists the code, and the target's kind is one it names. A Kind/2 whose
-- other_links are free leaves alone the codes it does not list.
CREATE FUNCTION core_kind_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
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
    PERFORM public.core_kind_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

-- ---- The warning of a kind in warn mode
-- One fact on the node that missed, written by core_kind_warn only when what it misses differs from the newest warning of that setup on it.
-- It only inserts, as the core's own source; only core_owner may call it.
CREATE FUNCTION core_shape_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE sql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  INSERT INTO public.fact (node, body, source)
    VALUES (nid, jsonb_build_object('op', 'shape.warn', 'setup', setup, 'kind', k, 'what', to_jsonb(what)), 'core')
$$;

-- The newest warning is read here, as core_owner: core_rec may add a fact, not read one.
CREATE FUNCTION core_kind_warn(nid uuid, setup uuid, k text, what text[]) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF (SELECT f.body->'what' FROM public.fact f
      WHERE f.body->>'op' = 'shape.warn' AND f.body->>'setup' = setup::text AND f.node = nid AND f.source = 'core'
      ORDER BY f.at DESC, f.id DESC LIMIT 1) IS NOT DISTINCT FROM to_jsonb(what) THEN RETURN; END IF;
  PERFORM public.core_shape_warn(nid, setup, k, what);
END$$;

-- Landing, which puts the kinds in force: packages/kinds-landing.sql.
