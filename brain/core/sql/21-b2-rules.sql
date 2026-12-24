-- core/sql/21-b2-rules.sql · schema step 9 · rules from setups, enforced in the database (spike B2; proven by spikes/b2-rules,
-- hostile writes through brain-api and as core_app directly, and core/tests/08_hostile.py "landed" cases).
--
-- LIMITS (what this does NOT enforce; docs/readiness.md line 6 carries the same list):
--   (a) enforcement keys on the kind name the writer puts in the body; a body with no kind, or another kind name, is not checked.
--   (b) nodes already in a scope are not re-checked when a setup lands there (later fix: a reconcile report at landing).
--       Except a Kind/2 in refuse mode: landing it checks every node of its kind in the scope first (b2_land_kinds).
--   (c) "in a scope" means containment (`in`, closure kind 5), not a grant to the group or membership.
--   (d) moving a large collection into a scope checks every node under it in one statement, unbounded.
--   (e) Kind/1 checks only that no undeclared field is present. Kind/2 also checks types, required fields, values, moves of
--       one field, link shapes and the natural key; in warn mode a miss writes one shape.warn record and the write goes on.
--   (f) a Gate dropped by a newer version keeps its old limit fact (later fix: landing removes limit facts sourced from the older version).
--   (g) the landing on "all" shows its `by` (the operator's id) to every caller.
--   (h) rows one statement can insert under core_app's 30 s cap with the evaluator on (a kind landed): about 33,000 text-body
--       or 29,000 JSON-body rows on the stand at load ~22 (03_record's 20,000-row insert: 17.7 s text, 20.6 s JSON median; the
--       evaluator adds 1.03-1.06x over triggers off; most of the time is the insert itself, ~830-1000 us a row there).
--       Real disk not measured. A kind landed nowhere costs one index probe (landed_kind_kname), no closure walk.
--   (i) a Kind/2 landed in refuse mode on "all" reads every node once, at that landing (26,236 nodes on the 30 Nov copy).
--
--
-- Landing. A group's admin lands a setup on a scope (a group or a collection; "all" for global) by adding ONE link:
--   scope -110-> setup        (kind 110 "lands"; link_rights: change on the scope, so only its admin lands — F5)
-- The setup node is {"kind":"Setup","name":N,"version":V,...} (global's collection carries name and version too).
-- The database then, in the same statement:
--   1 refuses a version that is not newer than the one landed under that name on that scope (forward only);
--   2 refuses a declaration whose shape it does not know (versioned shapes: SHAPE_KNOWN below);
--   3 snapshots what the setup carries (the nodes directly `in` it) into landed / landed_kind: later edits of the
--     setup's nodes change nothing until a newer version is landed;
--   4 kinds the older version declared and the newer one drops stay readable and become frozen (D-frozen);
--   5 a Gate carried with a fixed `limit` writes that limit on the scope as a limit fact (the gate of 09 then refuses);
--   6 global landed on "all": GlobalDeclaration D-depth sets core_setting in_depth; a setup landed on "all": the GlobalDeclarations
--     it carries are copied into landed_decl (64-declarations.sql, step 54).
-- A lands link is never ended: history stays as links, `landed` points at the current version.
--
-- Enforcement on every write (no API code involved, so core_app with plain SQL meets the same refusals):
--   node insert / edit, and every `in` link (for the moved node and everything under it): a node whose body kind K is declared
--   by a setup landed on "all" or on any collection/group it is in must carry only K's declared fields (+ kind, shape),
--   and may not be written at all while K is frozen there. SQLSTATE 23514 (the API answers 409).
--
-- Kind/2 (C14) declares more than names:
--   {"kind":"Kind","name":K,"shape":"Kind/2","mode":"warn"|"refuse",
--    "fields":{F:{"type":T,"max":N,"values":[..],"required":true}},
--    "moves":{"field":F,"start":[..],"to":{S:[from..]},"any":[..]},
--    "links":{"<code>":{"name":N,"to":[kinds]}}, "key":{"field":F,"prefix":P}}
--   warn: a miss writes one shape.warn record on the node (52-shape-warn.sql) and the write goes on. refuse: SQLSTATE 23514.
--   Kind/1 is refuse. A kind's mode moves only with a newer setup of the same name; one setup a kind on a scope, one name a
--   link code across every landed setup, and refuse is landed only on a scope where every node of the kind passes.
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
  spec   jsonb,                 -- Kind/2's declaration (C14); NULL for Kind/1 and once closed
  mode   text NOT NULL DEFAULT 'refuse' CHECK (mode IN ('warn', 'refuse')),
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
-- step 116: the nodes of a kind, by the kind their body names (b2_land_kinds and core_apply_diff read the nodes with no head through
-- it), in built-ins only: the index runs as the writing role, and the gate admits no index calling a function of the core. A body
-- that is a JSON object is in it under its kind (a superset of b2_json's: every reader checks b2_json again); one holding a u0000
-- or surrogate escape (backslash-u), which json->> may not read, is under '' instead, and every lookup reads '' too
CREATE INDEX node_b2_kind ON node ((CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END)) WHERE (CASE WHEN body IS JSON OBJECT AND body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN body::json->>'kind' WHEN body IS JSON OBJECT THEN '' END) IS NOT NULL;

-- the versioned shapes the evaluator understands; anything else in a setup is refused at landing
CREATE FUNCTION b2_shape_known(s text) RETURNS boolean LANGUAGE sql IMMUTABLE AS
$$ SELECT s IS NULL OR s IN ('Collection/1','Group/1','Start/1','Setup/1','Kind/1','Kind/2','Plan/1','Gate/1','Tool/1','Meter/1',
                              'Setting/1','GlobalDeclaration/1','SetupSource/1') $$;

-- Kind/2's own shape, read at landing; NULL when good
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

-- what one body misses against one Kind/2: type:F max:F value:F required:F move:F. old: the body before an edit, else NULL.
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

-- the natural key, read from C4's mechanism: a kind that declares key {field, prefix} is made under the key prefix || value, so
-- its id is that key's id (core.key, set by core_node_key and core_node_space_key around the insert); an edit of the field needs
-- the new key aliased to the node first (a core key.alias record)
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

-- one node against the kinds landed above it. ancs: the scopes it sits under (closure kind 5 plus any extra); "all" always.
-- old: the body before an edit (moves, key), else NULL. leaving: only whether the old kind is closed (an edit away from it).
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

CREATE FUNCTION b2_node() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.landed_kind) THEN RETURN NULL; END IF;     -- nothing landed: no cost
  IF TG_OP = 'UPDATE' THEN
    PERFORM public.b2_check(OLD.id, jsonb_build_object('kind', public.b2_json(OLD.body)->>'kind'), '{}', NULL, true);   -- leaving a frozen kind is an edit too
  END IF;
  PERFORM public.b2_check(NEW.id, public.b2_json(NEW.body), '{}',
                          CASE WHEN TG_OP = 'UPDATE' THEN coalesce(public.b2_json(OLD.body), '{}') END);
  RETURN NULL;
END$$;
CREATE TRIGGER b2_node AFTER INSERT OR UPDATE OF body ON node FOR EACH ROW EXECUTE FUNCTION b2_node();

-- an `in` link: the moved node and everything under it now sit under dst and dst's collections
CREATE FUNCTION b2_in() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
CREATE TRIGGER b2_in AFTER INSERT ON link FOR EACH ROW EXECUTE FUNCTION b2_in();

-- a declared link (code >= 100, not 110): the source's Kind/2 lists the code, and the target's kind is one it names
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

-- what a landing does with the kinds a setup carries (b2_land calls it under lock 7110): one setup a kind on a scope; the
-- older setup's kinds closed unless carried again; Kind/2 snapshot with its mode; one name a link code; refuse only on a
-- scope where every node of the kind passes; its refusal counts and names only what the caller may see (step 48)
CREATE FUNCTION b2_land_kinds(sc uuid, st uuid, was uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; bad text; prev jsonb; todo text[];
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
  -- what this scope held before the landing, by kind name: a refuse-mode kind landed again with the same declaration was enforced
  -- on every write since (b2_check, b2_in), so its records are not read again (step 85)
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
  -- the refuse-mode kinds this landing adds, turns to refuse, or whose fields it alters (step 85): only their records are read, as
  -- a record is met only with its kind's fields here (b2_shape with old = the body itself: no move misses); views, links and
  -- the rest of a declaration are not. None: no read
  todo := ARRAY(SELECT lk.kname FROM public.landed_kind lk
                 WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL
                   AND (prev IS NULL OR NOT prev ? lk.kname OR (prev->lk.kname->>'frozen')::boolean
                        OR prev->lk.kname->>'mode' IS DISTINCT FROM 'refuse'
                        OR prev->lk.kname->'spec'->'fields' IS DISTINCT FROM lk.spec->'fields')
                 ORDER BY lk.kname);
  IF cardinality(todo) = 0 THEN RETURN; END IF;
  -- step 105: the records of those kinds in two arms: nodes whose head (node_head, step 103) names one of them, through
  -- node_head_kind_at; and the nodes with no head (written before step 103) whose kind is one of them, through node_b2_kind
  -- (step 116: an index lookup, not a read of every such body). One read of the records, whatever the number of refuse-mode kinds
  -- (step 61): each body is parsed once (OFFSET 0 keeps the parse inside the read) and met with the kinds by name; the first kind
  -- by name with a miss is the one refused.
  SELECT lk.kname, count(*) FILTER (WHERE public.core_may_see(x.id)) AS vis,
         (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5] AS ids INTO d
    FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = ANY (todo))
          UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n
           WHERE (CASE WHEN n.body IS JSON OBJECT AND n.body !~* '[[.backslash.]]u(0000|d[89a-f])' THEN n.body::json->>'kind' WHEN n.body IS JSON OBJECT THEN '' END) = ANY (todo || ''::text)   -- step 116: node_b2_kind, then b2_json
             AND public.b2_json(n.body)->>'kind' = ANY (todo)
             AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) x
    JOIN public.landed_kind lk ON lk.kname = x.b->>'kind'
   WHERE lk.scope = sc AND lk.setup = st AND lk.mode = 'refuse' AND lk.spec IS NOT NULL AND lk.kname = ANY (todo)
     AND (sc = '00000000-0000-0000-0000-000000000001'
          OR x.id IN (SELECT c.node FROM public.closure c WHERE c.anc = sc AND c.kind = 5))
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
-- named after link_rights so the right to land is checked first (row triggers fire in name order)
CREATE TRIGGER rules_land BEFORE INSERT OR UPDATE OR DELETE ON link FOR EACH ROW EXECUTE FUNCTION b2_land();

-- the functions are the triggers' own: nobody calls them directly (a trigger runs regardless of EXECUTE)
REVOKE EXECUTE ON FUNCTION b2_json(text), b2_shape_known(text), b2_check(uuid, jsonb, uuid[], jsonb, boolean), b2_node(), b2_in(),
  b2_land(), b2_kind_bad(jsonb), b2_shape(jsonb, jsonb, jsonb), b2_key(uuid, jsonb, jsonb, jsonb), b2_link(uuid, uuid, int),
  b2_land_kinds(uuid, uuid, uuid, text) FROM PUBLIC;
