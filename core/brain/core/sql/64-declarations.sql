-- core/sql/64-declarations.sql · schema step 54 ("the empty brain is only its owner, and the core reads no record a package
-- wrote"). What brain-api serves and how a new account starts are no longer read from a node a package wrote at a fixed key
-- (operator:settings and the nodes it named). A Setup landed on "all" declares them: each GlobalDeclaration/1 it carries
--   {"kind":"GlobalDeclaration","shape":"GlobalDeclaration/1","key":K,"value":V}
-- is copied at the landing into landed_decl (the same snapshot as landed_kind: a later edit of the Setup's nodes changes nothing
-- until a newer version lands), and the core reads them only through core_declarations().
--
-- The keys the core reads (anything else a setup carries under another key is not the core's and is not copied):
--   web.shell                     {served path: node id}            the panel shell's files
--   web.page_frame                node id                           the page document
--   web.path:<path>               node id                           a public path on the operator's web origin
--   web.route:<METHOD> <path>     {answer: {status, body}} | {signed_out: {status, body}}   a declared /api/* answer
--   account.new:<key>             {body, rights: [{group, kind}]}   a node a new account gets at <key> in its own group's key space
--   account.right:<key>:<group>   {kind: see|change}                another setup's group's right on account.new:<key> nodes
--   account.first_grant           {connection, automation, days, service, kind, writers, reader_calls, collection, bytes_calls, bytes_limits}
--   account.grant:<provider>      {connection, automation, days}
--   connect:<name>                {do, title, text, label, provider|scheme, spec, page}
--   sensor:<name>                 true
--   press.server                  {role, group, link, kind, request, key, target, hosts, window, presses}
--   web.host:<hostname>           {paths: {served path: node id}}   a web host the package serves (8 Dec 2026: it goes
--                                                                   to the app);   the request's Host header picks the map
-- Link names: the LinkKind records ({kind: LinkKind, code, name} or {kind: LinkKinds, names: {code: name}}) a setup landed on "all"
-- carries, read through core_link_names().
-- Held: the Setup's body lists the node ids it holds, {"kind":"Setup", ..., "holds": [id, ...]} (resolved at install; a group can
-- never be filed `in` anything, R5). At a landing on "all" the core (1) checks that every id a declaration names is one the setup
-- holds; (2) refuses an id another landed setup holds (landed_hold's key); (3) requires the lander may change each held id;
-- (4) snapshots the list into landed_hold, so a later edit of the body changes nothing until a newer version lands; (5) refuses
-- holding "all", the owner, a person's sign-in identity, the operator's group or a member of it, or a group that
-- administers "all" (holds change on it) or a member of one; (6) releases what a newer version no longer holds, with every
-- declaration that named it. Ending the setup (uninstall) releases everything. Kinds keep their own `in`-based carrying (landed_kind).
--
-- Core settings (core_setting.value, read by anyone, written only through core_setting_set by a member of the operator's group,
-- in effect at once; no value means its default, core_setting_defaults(), which is code): worker_on (true|false: the worker runs
-- automations), broker_identity (the broker's identity id, never the operator's; null: none), own_hosts (the brain's own serving
-- host names, which no package declares), operator_email (the address the first operator was named by at install, lowercase;
-- null: none named). No setup declares any of them. Collection depth (core_setting.val in_depth, which a landed D-depth sets) and the
-- policy limits (the operator:limits record) are as at step 53.
-- Hosts: a setup declares web.host:<hostname> (lowercase DNS, at most 253 characters), never one of the brain's own serving hosts
-- (core setting own_hosts: those names and every name under them). The old operator record web:host:<host> is not read.
--
-- Rules, enforced at the landing (SQLSTATE 23514, the API answers 409):
--   1 one setup a key: a key landed by another setup (another name) refuses the landing; a newer version of the same setup replaces
--     its own keys and drops the ones it no longer carries;
--   2 every node id a declaration names (pages, the automation, the writers, groups) is held by the same setup (its `holds`);
--   3 a key the core reads with a malformed value refuses the landing.
-- Uninstall: ending the setup (node.end) removes its declarations; undoing that end (node.unend) copies them again while "all"'s
-- landing still names that setup, refused when another setup declared one of its keys meanwhile.
-- An account.right whose account.new key is not landed writes nothing (brain-api reads the two together); it stays recorded with
-- the setup that granted it and goes with that setup.
-- Nothing declared: brain-api fails closed (404 on every served path, no account nodes, no Grant, no sensors).
SET ROLE core_owner;

CREATE TABLE landed_decl (
  key   text PRIMARY KEY,
  setup uuid NOT NULL,             -- the Setup node that carries it (the version landed on "all")
  name  text NOT NULL,             -- that Setup's name: a newer version of the same name replaces its own keys
  value jsonb NOT NULL,
  by    uuid NOT NULL              -- who landed it
);
CREATE INDEX landed_decl_setup ON landed_decl (setup);
CREATE INDEX landed_decl_name ON landed_decl (name);
-- step 90 (speed): step 84's evaluator reads its declarations with the LIKE below on each link written; the key's own index
-- serves no LIKE unless the collation is C, so this partial index, on that same predicate, keeps only those keys
CREATE INDEX landed_decl_write_rule ON landed_decl (key text_pattern_ops) WHERE key LIKE 'write.rule:%';
-- what each setup landed on "all" holds: one setup an id
CREATE TABLE landed_hold (
  id    uuid PRIMARY KEY,
  setup uuid NOT NULL,
  name  text NOT NULL
);
CREATE INDEX landed_hold_setup ON landed_hold (setup);
CREATE INDEX landed_hold_name ON landed_hold (name);
-- no policy and no grant: only the functions below (core_owner) read or write them
ALTER TABLE landed_decl ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_decl FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_hold ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_hold FORCE ROW LEVEL SECURITY;

-- a key the core reads -> true; a key in the core's namespaces that is malformed -> false; any other key -> NULL (not the core's)
CREATE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k IN ('web.shell', 'web.page_frame', 'account.first_grant', 'press.server') THEN true
    WHEN k ~ '^web[.]path:/[!-~]{0,255}$' THEN true
    WHEN k ~ '^web[.]route:(GET|POST|PUT|PATCH|DELETE) /[!-~]{0,255}$' THEN true
    WHEN k ~ '^account[.]new:[a-z][a-z0-9_-]{0,63}$' THEN true
    WHEN k ~ '^account[.]right:[a-z][a-z0-9_-]{0,63}:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN true
    WHEN k ~ '^account[.]grant:[a-z][a-z0-9_]{0,40}$' THEN true
    WHEN k ~ '^connect:[a-z][a-z0-9-]{0,31}$' THEN true
    WHEN k ~ '^sensor:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core)[.]' OR k ~ '^(connect|sensor):' THEN false
  END $$;

-- what is wrong with one declaration's value, NULL when nothing (the shapes only; brain-api checks every field again where it reads)
CREATE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE
    WHEN k = 'web.shell' AND (jsonb_typeof(v) IS DISTINCT FROM 'object'
         OR EXISTS (SELECT 1 FROM jsonb_each(v) e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'))
      THEN 'web.shell is {served path: node id}'
    WHEN (k = 'web.page_frame' OR k LIKE 'web.path:%') AND jsonb_typeof(v) IS DISTINCT FROM 'string' THEN k || ' is a node id'
    WHEN k LIKE 'web.route:%' AND NOT (jsonb_typeof(v) = 'object' AND (v ? 'answer' OR v ? 'signed_out')
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('answer', 'signed_out'))
         AND coalesce(jsonb_typeof(v->'answer'), 'object') = 'object' AND coalesce(jsonb_typeof(v->'signed_out'), 'object') = 'object')
      THEN k || ' is {answer} or {signed_out}: fixed answers, nothing that runs'
    WHEN k LIKE 'account.new:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'body') = 'object'
         AND jsonb_typeof(v->'rights') = 'array')
      THEN k || ' is {body, rights}'
    WHEN k LIKE 'account.new:%' AND EXISTS (SELECT 1 FROM jsonb_array_elements(v->'rights') r
         WHERE jsonb_typeof(r) <> 'object' OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' OR coalesce(r->>'kind', '') NOT IN ('see', 'change'))
      THEN k || ': each right is {group: a group id, kind: see|change}'
    WHEN k LIKE 'account.right:%' AND coalesce(v->>'kind', '') NOT IN ('see', 'change') THEN k || ' is {kind: see|change}'
    WHEN (k = 'account.first_grant' OR k LIKE 'account.grant:%' OR k LIKE 'connect:%' OR k = 'press.server')
         AND jsonb_typeof(v) IS DISTINCT FROM 'object' THEN k || ' is an object'
    WHEN k LIKE 'sensor:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
  END $$;

-- the node ids one declaration names (each must be held by its setup)
CREATE FUNCTION b2_decl_ids(k text, v jsonb) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
  SELECT array_remove(CASE
    WHEN k = 'web.shell' THEN ARRAY(SELECT e.value FROM jsonb_each_text(v) e)
    WHEN k LIKE 'web.host:%' THEN ARRAY(SELECT e.value FROM jsonb_each_text(v->'paths') e)
    WHEN k = 'web.page_frame' OR k LIKE 'web.path:%' THEN ARRAY[v #>> '{}']
    WHEN k LIKE 'account.new:%' THEN ARRAY(SELECT r->>'group' FROM jsonb_array_elements(v->'rights') r)
    WHEN k LIKE 'account.right:%' THEN ARRAY[split_part(k, ':', 3)]
    WHEN k = 'account.first_grant' THEN ARRAY[v->>'automation', v->>'writers']
    WHEN k LIKE 'account.grant:%' THEN ARRAY[v->>'automation']
    WHEN k = 'press.server' THEN ARRAY[v->>'group']
    ELSE '{}'::text[] END, NULL) $$;

-- the landing's part (b2_land calls it under lock 7110, after the kinds): on "all", the declarations setup st (named nm) carries
CREATE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d record; k text; ok boolean; bad text; i text; ks text[] := '{}'; vs jsonb[] := '{}'; carried uuid[]; hj jsonb; h uuid;
        gone text[];
BEGIN
  IF sc <> '00000000-0000-0000-0000-000000000001' THEN RETURN; END IF;   -- declarations count only on "all"
  SELECT public.b2_json(n.body)->'holds' INTO hj FROM public.node n WHERE n.id = st;
  IF hj IS NOT NULL AND (jsonb_typeof(hj) <> 'array' OR EXISTS (SELECT 1 FROM jsonb_array_elements(hj) x
        WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')) THEN
    RAISE EXCEPTION 'setup %: holds is a list of node ids', nm USING ERRCODE = '23514';
  END IF;
  carried := ARRAY(SELECT DISTINCT (x #>> '{}')::uuid FROM jsonb_array_elements(coalesce(hj, '[]')) x);
  FOREACH h IN ARRAY carried LOOP
    IF h = '00000000-0000-0000-0000-000000000001' OR h = public.core_operator()
       OR EXISTS (SELECT 1 FROM public.core_identity c WHERE c.id = h) THEN
      RAISE EXCEPTION 'setup % may not hold %: «all», the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF h = public.core_operator_group() OR public.core_operator_member(h) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                 AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                 AND (a.src = h OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = h AND c.anc = a.src AND c.kind = 1))) THEN
      RAISE EXCEPTION 'setup % may not hold %: the operator''s group and its members are nobody''s package', nm, h USING ERRCODE = '23514';
    END IF;
    IF NOT public.core_may_change(h) THEN
      RAISE EXCEPTION 'setup % holds %, which the lander may not change', nm, h USING ERRCODE = '42501';
    END IF;
    SELECT x.name INTO k FROM public.landed_hold x WHERE x.id = h AND x.name <> nm;
    IF FOUND THEN RAISE EXCEPTION 'setup % holds %, which setup % holds: one setup an id', nm, h, k USING ERRCODE = '23514'; END IF;
  END LOOP;
  FOR d IN SELECT public.b2_json(n.body) AS b FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = st AND l.kind = 5 LOOP
    CONTINUE WHEN d.b->>'kind' IS DISTINCT FROM 'GlobalDeclaration' OR jsonb_typeof(d.b->'key') IS DISTINCT FROM 'string';
    k := d.b->>'key';
    ok := public.b2_decl_key(k);
    CONTINUE WHEN ok IS NULL;                                            -- not a key the core reads
    IF NOT ok THEN RAISE EXCEPTION 'setup % declares %: not a key the core reads', nm, k USING ERRCODE = '23514'; END IF;
    IF NOT d.b ? 'value' THEN RAISE EXCEPTION 'setup % declares % with no value', nm, k USING ERRCODE = '23514'; END IF;
    bad := public.b2_decl_bad(k, d.b->'value');
    IF bad IS NOT NULL THEN RAISE EXCEPTION 'setup %: %', nm, bad USING ERRCODE = '23514'; END IF;
    IF k LIKE 'web.host:%' AND EXISTS (SELECT 1 FROM public.core_settings() s
         CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(coalesce(s.value, s.fallback)) = 'array'
                                                           THEN coalesce(s.value, s.fallback) ELSE '[]' END) o
         WHERE s.key = 'own_hosts' AND (substr(k, 10) = o OR substr(k, 10) LIKE '%.' || o)) THEN
      RAISE EXCEPTION 'setup % declares %: the brain''s own serving host is never a package''s', nm, k USING ERRCODE = '23514';
    END IF;
    FOREACH i IN ARRAY public.b2_decl_ids(k, d.b->'value') LOOP
      ok := i ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$';
      IF ok THEN ok := i::uuid = ANY (carried); END IF;
      IF NOT ok THEN
        RAISE EXCEPTION 'setup %: % names %, which the setup does not hold', nm, k, i USING ERRCODE = '23514';
      END IF;
    END LOOP;
    IF k = ANY (ks) THEN RAISE EXCEPTION 'setup % declares % twice', nm, k USING ERRCODE = '23514'; END IF;
    ks := ks || k; vs := vs || (d.b->'value');
  END LOOP;
  SELECT x.key, x.name INTO d FROM public.landed_decl x WHERE x.key = ANY (ks) AND x.name <> nm ORDER BY x.key LIMIT 1;
  IF FOUND THEN
    RAISE EXCEPTION 'declaration % is landed by setup %: one setup a key', d.key, d.name USING ERRCODE = '23514';
  END IF;
  -- (6) what the older version held and this one does not: released, with every declaration that named it
  gone := ARRAY(SELECT x.id::text FROM public.landed_hold x WHERE x.name = nm AND NOT x.id = ANY (carried));
  IF cardinality(gone) > 0 THEN
    DELETE FROM public.landed_decl x WHERE public.b2_decl_ids(x.key, x.value) && gone;
  END IF;
  DELETE FROM public.landed_hold WHERE name = nm;
  INSERT INTO public.landed_hold (id, setup, name) SELECT u, st, nm FROM unnest(carried) u;
  DELETE FROM public.landed_decl WHERE name = nm;                       -- the older version's keys, the dropped ones included
  INSERT INTO public.landed_decl (key, setup, name, value, by)
    SELECT ks[j], st, nm, vs[j], public.core_caller() FROM generate_subscripts(ks, 1) j;
END$$;

-- uninstall: an ended setup's declarations go; an undone end copies them again while "all"'s landing still names that setup
CREATE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = NEW.node;
    DELETE FROM public.landed_decl WHERE setup = NEW.node;
    RETURN NULL;
  END IF;
  SELECT l.name INTO nm FROM public.landed l WHERE l.scope = '00000000-0000-0000-0000-000000000001' AND l.setup = OLD.node;
  IF FOUND THEN
    PERFORM pg_advisory_xact_lock(7110);
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', OLD.node, nm);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_decl_end AFTER INSERT OR DELETE ON node_end FOR EACH ROW EXECUTE FUNCTION b2_decl_end();

-- what the core reads: every declaration landed on "all" by a setup that is not ended, by key. Anyone may call it: what brain-api
-- serves to everyone is declared here (served paths, the routes' fixed answers, what a new account gets); nothing private.
CREATE FUNCTION core_declarations() RETURNS TABLE (key text, setup uuid, name text, value jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, d.setup, d.name, d.value FROM public.landed_decl d
   WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
   ORDER BY d.key $$;

-- link names: the LinkKind records carried by the setups landed on "all" (current version, not ended); the earliest landing names a
-- code first. Only codes 100..32767 but 110 (a name never stands for a core kind)
CREATE FUNCTION core_link_names() RETURNS TABLE (code int, name text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (x.code) x.code, x.name FROM (
    SELECT (CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'code' ELSE e.key END) AS c,
           CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'name' ELSE e.value #>> '{}' END AS name, ld.at, n.id
      FROM public.landed ld
      JOIN public.link l ON l.dst = ld.setup AND l.kind = 5
      JOIN public.node n ON n.id = l.src
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) j
      LEFT JOIN LATERAL jsonb_each(CASE WHEN j.b->>'kind' = 'LinkKinds' AND jsonb_typeof(j.b->'names') = 'object' THEN j.b->'names' END) e ON true
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND j.b->>'kind' IN ('LinkKind', 'LinkKinds')
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = n.id)) y
  CROSS JOIN LATERAL (SELECT CASE WHEN y.c ~ '^[0-9]{3,5}$' THEN y.c::int END AS code, y.name) x
  WHERE x.code BETWEEN 100 AND 32767 AND x.code <> 110 AND x.name ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'
  ORDER BY x.code, y.at, y.id $$;

-- core settings (step 54, NODATA): the core's own table keeps only what an operator set (core_setting.value). The defaults are code,
-- below (core_setting_defaults): a brain where nobody set a value reads its default, and this step writes no row. Collection depth
-- (in_depth, val, which 04-closure reads) and the policy limits (the operator:limits record, limits.py) are not core settings here and
-- stay as they are (8 Dec 2026: they leave the core in their own slice, each automation declaring its bounds)
ALTER TABLE core_setting ADD COLUMN value jsonb;
-- the defaults: worker_on true (the worker runs), broker_identity none, own_hosts none (the deployment names its brain's own serving
-- hosts through core_setting_set; the core names no product), operator_email none. A key not listed here is not a core setting
CREATE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb) $$;
-- every core setting: (key, value set, default)
CREATE FUNCTION core_settings() RETURNS TABLE (key text, value jsonb, fallback jsonb) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, s.value, d.fallback
    FROM public.core_setting_defaults() d LEFT JOIN public.core_setting s ON s.key = d.key ORDER BY d.key $$;
-- the broker's identity may hold no operator rights (connections.broker_identity reads it again at every use): never the operator's id,
-- never the operator's group or a member of it (core_operator_member), never a group that administers "all" or a member of one
CREATE FUNCTION core_broker_ok(b uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT b IS NOT NULL AND b IS DISTINCT FROM public.core_operator() AND b IS DISTINCT FROM public.core_operator_group()
     AND NOT public.core_operator_member(b)
     AND NOT EXISTS (SELECT 1 FROM public.link a WHERE a.dst = '00000000-0000-0000-0000-000000000001' AND a.kind = 3
                        AND a.src <> '00000000-0000-0000-0000-000000000001' AND (a.until IS NULL OR a.until > now())
                        AND (a.src = b OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = b AND c.kind = 1 AND c.anc = a.src))) $$;

CREATE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers «all»'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;


-- core_account_rights as of 63-operator-group.sql (called by a member), and a right may name its group by id (a landed
-- declaration names groups by id); a key is still the operator's node at that key, as before
CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'only the operator applies the settings to an account' USING ERRCODE = '42501';
  END IF;
  IF jsonb_typeof(entries) IS DISTINCT FROM 'array' OR jsonb_array_length(entries) > 8 THEN
    RAISE EXCEPTION 'entries are a list of at most 8' USING ERRCODE = '22023';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) THEN RETURN 0; END IF;
  FOR e IN SELECT x FROM jsonb_array_elements(entries) x LOOP
    CONTINUE WHEN jsonb_typeof(e->'key') IS DISTINCT FROM 'string' OR jsonb_typeof(e->'rights') IS DISTINCT FROM 'array';
    PERFORM set_config('core.caller', person::text, true);
    g := public.core_key_id('account-group:' || person::text);
    n := public.core_space_key_id(g, e->>'key');
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n);
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      CONTINUE WHEN k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string';
      IF r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        holder := (r->>'group')::uuid;                            -- step 54: the Group's id, as a landed declaration names it
      ELSE
        PERFORM set_config('core.caller', op::text, true);
        holder := public.core_key_id(r->>'group');                -- before step 54: the operator's node at that key
        PERFORM set_config('core.caller', person::text, true);
      END IF;
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k);   -- as the Person: the rules judge it as at sign-in
        added := added + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
  END LOOP;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN added;
END$$;

REVOKE EXECUTE ON FUNCTION b2_decl_key(text), b2_decl_bad(text, jsonb), b2_decl_ids(text, jsonb), b2_land_decls(uuid, uuid, text),
  b2_decl_end(), core_declarations(), core_link_names(), core_broker_ok(uuid), core_setting_set(text, jsonb),
  core_setting_defaults(), core_settings() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_declarations(), core_link_names(), core_broker_ok(uuid), core_setting_set(text, jsonb),
  core_setting_defaults(), core_settings() TO core_app;

-- core_declared as of 63-operator-group.sql, and a call under an automation's cause (core.cause set: a worker step) counts no writer
-- as the operator's: no tool or setup is the operator's (tv, sv) and no operator landing supersedes, as core_is_operator answers
CREATE OR REPLACE FUNCTION core_declared(sh uuid)
RETURNS TABLE (tid uuid, body text, rev int, sid uuid, shared boolean, tv boolean, landed_seq bigint, sv boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; ops uuid[] := CASE WHEN public.core_is_operator_scope(me) THEN   -- under an automation's cause no writer is the operator (core_is_operator)
                             ARRAY(SELECT public.core_operator_walk(NULL)   -- live member links only, as core_operator_member: an ended group on the path counts for no one (C16)
                             UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL))   -- no person in the group (or no group): the operator alone (core_operator_member)
                             ELSE '{}'::uuid[] END;
BEGIN
  IF me IS NULL OR public.core_caller_ended() THEN RETURN; END IF;   -- C16
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  RETURN QUERY
    WITH c AS MATERIALIZED (
      SELECT t.id AS tid, t.by AS tby, s.id AS sid, s.by AS sby
        FROM public.node t JOIN public.link l ON l.src = t.id AND l.kind = 5 JOIN public.node s ON s.id = l.dst
       WHERE t.body LIKE '%"Tool"%' AND (s.body LIKE '%"Setup"%' OR s.body LIKE '%"Collection"%')
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)       -- ended: the Tool
         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)),     -- ended: its Setup or Collection
    lg AS MATERIALIZED (
      SELECT x.src, x.dst, x.seq FROM unnest(g) AS m(id) JOIN public.link x ON x.src = m.id AND x.kind = 110
       WHERE x.dst IN (SELECT c.sid FROM c)
         AND EXISTS (SELECT 1 FROM public.landed d WHERE d.scope = x.src AND d.setup = x.dst)),   -- landed: the current version only
    sp AS MATERIALIZED (                                                                       -- step 95: each operator-written Setup
      SELECT s.id, j->>'name' AS nm,                                                          -- of c read once: its name and version
             CASE WHEN jsonb_typeof(j->'version') = 'number' THEN (j->>'version')::numeric ELSE 0 END AS ver
        FROM public.node s, LATERAL (SELECT public.b2_json(s.body) AS j) b
       WHERE s.id IN (SELECT c.sid FROM c WHERE c.sby = ANY (ops))),
    k AS MATERIALIZED (
      SELECT c.* FROM c
       WHERE c.sid IN (SELECT lg.dst FROM lg)
          OR (c.sby = ANY (ops) AND NOT EXISTS (                                               -- operator: unless superseded on the caller's side
                SELECT 1 FROM sp JOIN public.landed d ON d.scope = ANY (g)
                 WHERE sp.id = c.sid AND d.setup <> c.sid
                   AND d.name = sp.nm
                   AND d.version >= sp.ver
                   AND (d.by = ANY (ops)                                                       -- only the operator's own landing,
                        OR EXISTS (SELECT 1 FROM public.node s2 WHERE s2.id = d.setup AND s2.by = ANY (ops)))))),   -- or a Setup the operator wrote
    a AS MATERIALIZED (
      SELECT v.id, v.chg FROM public.core_access(ARRAY(SELECT k.tid FROM k UNION SELECT k.sid FROM k UNION SELECT lg.src FROM lg
                                                       UNION SELECT sh WHERE sh IS NOT NULL)) v)
    SELECT k.tid, t.body, t.rev, k.sid,
           (k.sid = sh OR EXISTS (SELECT 1 FROM public.link x WHERE x.src = k.sid AND x.kind = 5 AND x.dst = sh
                                    AND (sh IN (SELECT a.id FROM a)
                                         OR EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = k.sid AND cr.holder = me)))),
           (k.tby = ANY (ops)),
           (SELECT lg.seq FROM lg WHERE lg.dst = k.sid AND lg.src IN (SELECT a.id FROM a) ORDER BY lg.seq LIMIT 1),
           (k.sby = ANY (ops))
      FROM k JOIN public.node t ON t.id = k.tid
     WHERE k.tid IN (SELECT a.id FROM a) AND k.sid IN (SELECT a.id FROM a);
END$$;

-- never empty, judged on the links as they were BEFORE the statement (link_operator_gone): "under the operator's group" and "the
-- persons under a removed link's source" walk the live member links plus the ones the statement removed, so one statement that
-- cuts P->S and S->G together (core_erase_self by the sole change holder of a group inside the operator's group) is judged as two
-- removals of what was there. What is left is still judged after it (core_operator_remains, core_operator_member).
-- the nodes under x (x included) over live member links whose source has not ended, plus the removed links (gs[i] -> gd[i])
CREATE FUNCTION core_operator_below_was(x uuid, gs uuid[], gd uuid[]) RETURNS SETOF uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE dn(node) AS (
    SELECT x
    UNION
    SELECT e.src FROM dn JOIN (SELECT l.src, l.dst FROM public.link l WHERE l.kind = 1 AND (l.until IS NULL OR l.until > now())
                               UNION ALL SELECT u.s, u.d FROM unnest(gs, gd) u(s, d)) e ON e.dst = dn.node
     WHERE NOT EXISTS (SELECT 1 FROM public.node_end n WHERE n.node = e.src))
  SELECT node FROM dn
$$;
CREATE OR REPLACE FUNCTION link_operator_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE g uuid := public.core_operator_group(); o uuid; gs uuid[]; gd uuid[]; b uuid[]; r record; took boolean := false; op_out boolean := false;
BEGIN
  IF g IS NULL THEN RETURN NULL; END IF;
  SELECT array_agg(x.src), array_agg(x.dst) INTO gs, gd FROM gone x WHERE x.kind = 1 AND (x.until IS NULL OR x.until > now());
  IF gs IS NULL THEN RETURN NULL; END IF;
  b := ARRAY(SELECT public.core_operator_below_was(g, gs, gd));          -- the operator's group and everything under it, before
  o := public.core_operator();
  FOR r IN SELECT DISTINCT x.src FROM unnest(gs, gd) x(src, dst) WHERE x.dst = ANY (b) LOOP   -- a removed member link that was under g
    IF NOT took AND EXISTS (SELECT 1 FROM public.core_operator_below_was(r.src, gs, gd) w(node)
                              JOIN public.core_identity i ON i.id = w.node JOIN public.node n ON n.id = w.node
                             WHERE pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = 'Person') THEN took := true; END IF;
    IF NOT op_out AND o IS NOT NULL AND o IN (SELECT public.core_operator_below_was(r.src, gs, gd)) THEN op_out := true; END IF;
  END LOOP;
  IF took AND NOT public.core_operator_remains(NULL) THEN              -- the statement took a person out, and no person is left
    RAISE EXCEPTION 'the last member of the operator''s group is never removed (P147)' USING ERRCODE = '42501';
  END IF;
  IF op_out AND NOT public.core_operator_member(o) THEN
    RAISE EXCEPTION 'the first operator''s id stays a member of the operator''s group (P147)' USING ERRCODE = '42501';
  END IF;
  RETURN NULL;
END$$;
REVOKE EXECUTE ON FUNCTION core_operator_below_was(uuid, uuid[], uuid[]) FROM PUBLIC;
