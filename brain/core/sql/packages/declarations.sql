-- Declarations: what a setup landed on "all" tells the core. The core names no package and reads no record a package wrote at a fixed
-- key; it reads these.
--
-- A setup carries nodes {"kind":"GlobalDeclaration","shape":"GlobalDeclaration/1","key":K,"value":V}. The keys the core knows:
--   web.shell, web.page_frame, web.path:<path>, web.route:<METHOD> <path>, web.host:<hostname>   pages and answers the API serves
--   account.new:<key>, account.right:<key>:<group>, account.first_grant, account.grant:<provider>   what a new account starts with
--   connect:<name>, sensor:<name>, press.server, inbox:<name>                                    connections, sensors, buttons, inboxes
--   lease.guard:<Kind>                                                                           work/agent-sessions.sql
--   write.rule:<class>:<op>:<link>:<holder>:<Kind>                                               access/rules.sql
--   erase.keep:<Kind>, erase.person:<Kind>                                                       records/erase.sql
-- b2_decl_bad below says what each value must look like. Any other key is not the core's and is not copied.
--
-- The rules at a landing (SQLSTATE 23514; the API answers 409):
--   · one setup a key; a newer version of the same setup replaces its own keys and drops the ones it no longer carries
--   · every node a declaration names is held by the same setup: its body lists them in `holds`, one setup holds a node, and the lander
--     may change each. "all", the operator, a person's identity, the operator's group and a group that administers "all" are never held
--   · a key with a malformed value refuses the landing
-- Ending the setup takes its declarations away for everyone, and undoing the end copies them again. Both are an operator's act.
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
-- The write rules' evaluator reads its declarations with LIKE 'write.rule:%' on every link written. The key's own index serves no LIKE
-- unless the collation is C, so this one, on that predicate, holds only those keys.
CREATE INDEX landed_decl_write_rule ON landed_decl (key text_pattern_ops) WHERE key LIKE 'write.rule:%';
-- What each setup landed on "all" holds: one setup an id.
CREATE TABLE landed_hold (
  id    uuid PRIMARY KEY,
  setup uuid NOT NULL,
  name  text NOT NULL
);
CREATE INDEX landed_hold_setup ON landed_hold (setup);
CREATE INDEX landed_hold_name ON landed_hold (name);
-- No policy and no grant: only the functions below read or write them.
ALTER TABLE landed_decl ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_decl FORCE ROW LEVEL SECURITY;
ALTER TABLE landed_hold ENABLE ROW LEVEL SECURITY;
ALTER TABLE landed_hold FORCE ROW LEVEL SECURITY;

-- ---- Is a declaration well formed
-- true: a key the core reads. false: a key in one of the core's namespaces, malformed. NULL: not the core's.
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
    WHEN k ~ '^inbox:[a-z][a-z0-9-]{0,40}$' THEN true
    WHEN k ~ '^lease[.]guard:[A-Z][A-Za-z0-9]{0,63}$' THEN true
    WHEN k ~ '^write[.]rule:(automation|task|connector|open|plain):(add|end):(see|change|in):(any|self|connections):[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true
    WHEN k ~ '^erase[.]person:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true   -- a kind whose records about a person go with them
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- a kind whose records a person's erase keeps, unlinked
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease|write|erase)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- What is wrong with a value, NULL when nothing. Only its shape: the API checks every field again where it reads it.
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
    WHEN k LIKE 'inbox:%' AND NOT coalesce(jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'title') = 'string'
         AND jsonb_typeof(v->'kind') = 'string' AND jsonb_typeof(v->'where') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x NOT IN ('title', 'kind', 'where', 'show', 'lim', 'per'))
         AND (NOT v ? 'per' OR (jsonb_typeof(v->'per') = 'string' AND v->>'per' ~ '^record([.][A-Za-z_][A-Za-z0-9_]{0,63}){1,6}$'
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- per, a record field path (reading/conditions.sql)
      THEN k || ' is {title, kind, where, show?, lim?, per?}: per is a record field path, record.<field>[.<field>]'
    WHEN k LIKE 'lease.guard:%' AND NOT coalesce(jsonb_typeof(v) = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'allow')
         AND (NOT v ? 'allow' OR (jsonb_typeof(v->'allow') = 'object' AND (SELECT count(*) FROM jsonb_object_keys(v->'allow')) BETWEEN 1 AND 8
              AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'allow') e WHERE e.key !~ '^[a-z][a-z0-9_]{0,63}$' OR jsonb_typeof(e.value) <> 'string'
                                                                      OR length(e.value #>> '{}') > 200))), false)
      THEN k || ' is {} or {allow: {field: text, ...}}: 1 to 8 fields'
    WHEN k LIKE 'web.host:%' AND NOT (jsonb_typeof(v) = 'object' AND jsonb_typeof(v->'paths') = 'object'
         AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(v) x WHERE x <> 'paths')
         AND NOT EXISTS (SELECT 1 FROM jsonb_each(v->'paths') e WHERE jsonb_typeof(e.value) <> 'string' OR left(e.key, 1) <> '/'
                                                                   OR length(e.key) > 256))
      THEN k || ' is {paths: {served path: node id}}'
    WHEN k LIKE 'write.rule:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
    WHEN k LIKE 'erase.person:%' AND (jsonb_typeof(v) <> 'string' OR v #>> '{}' !~ '^[a-z][a-z0-9_]{0,63}$') THEN k || ' is the name of a field'
    WHEN k LIKE 'erase.keep:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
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

-- ---- Copying them at a landing, removing them at an end
-- The write rules somebody approved: a write.rule key lands only once a row here names it. Only a schema step writes a row; the
-- application may not even read them. words: where the approval is.
CREATE TABLE core_write_rule_yes (
  key   text PRIMARY KEY CHECK (key ~ '^write[.]rule:'),
  words text NOT NULL CHECK (length(words) BETWEEN 8 AND 400),
  at    timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE core_write_rule_yes ENABLE ROW LEVEL SECURITY;    -- and no policy: no role but the owner reads it
REVOKE ALL ON core_write_rule_yes FROM PUBLIC, core_app;
-- b2_land calls it under lock 7110, after the kinds. A write rule must be for a kind the same setup declares, and lands only once
-- core_write_rule_yes names it: a new one widens who may write.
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
      RAISE EXCEPTION 'setup % may not hold %: "all", the owner and a person''s sign-in identity are nobody''s package', nm, h USING ERRCODE = '23514';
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
  FOR d IN SELECT f.b FROM public.b2_filed(st) f LOOP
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
    -- write.rule (access/rules.sql): a package's row names a Kind this same setup declares (landed just before, b2_land_kinds)
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = sc AND lk.setup = st
                                               AND lk.kname = split_part(k, ':', 6) AND lk.fields IS NOT NULL) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule names only a kind the same setup declares', nm, k USING ERRCODE = '23514';
    END IF;
    -- the owner's yes, in the database
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.core_write_rule_yes y WHERE y.key = k) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule widens who may write, and lands only with the operator''s approval (core_write_rule_yes)', nm, k
        USING ERRCODE = '42501';
    END IF;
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

CREATE FUNCTION b2_decl_end() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n uuid; nm text;
BEGIN
  IF TG_OP = 'INSERT' THEN n := NEW.node; ELSE n := OLD.node; END IF;
  IF public.b2_landed_all(n) IS NULL THEN RETURN NULL; END IF;          -- not landed on "all": it declares and holds nothing there
  PERFORM pg_advisory_xact_lock(7110);
  nm := public.b2_landed_all(n);                                        -- read again: a newer version may have landed meanwhile
  IF nm IS NOT NULL AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'setup % is landed on "all": only the operator ends it or brings it back', nm USING ERRCODE = '42501';
  END IF;
  IF TG_OP = 'INSERT' THEN
    DELETE FROM public.landed_hold WHERE setup = n;
    DELETE FROM public.landed_decl WHERE setup = n;
  ELSIF nm IS NOT NULL THEN
    PERFORM public.b2_land_decls('00000000-0000-0000-0000-000000000001', n, nm);
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER b2_decl_end AFTER INSERT OR DELETE ON node_end FOR EACH ROW EXECUTE FUNCTION b2_decl_end();

-- ---- Reading them
-- Every declaration in force, by key: landed on "all" by a setup that has not ended. Anyone may call it: nothing in it is private.
CREATE FUNCTION core_declarations() RETURNS TABLE (key text, setup uuid, name text, value jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT d.key, d.setup, d.name, d.value FROM public.landed_decl d
   WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
   ORDER BY d.key $$;

-- How many rights that a declaration gave on a new account's records still stand though no declaration in force names them any more: the setup
-- was ended, or a newer version leaves the right out or gives another kind. They stay by design (core_account_rights); this only counts them.
-- A right that was ended, or was given again by hand, is not counted. It reads core_declared_right once, and for each row the link by its key,
-- the record's maker by its key, and the few account declarations; no history. A declaration names a right's group by id or, in an older brain,
-- by the operator's key, as core_account_rights reads it.
CREATE FUNCTION core_declared_left_count() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH named AS MATERIALIZED (
      SELECT split_part(x.key, ':', 2) AS k, CASE WHEN r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN r->>'group'
                    WHEN length(r->>'group') BETWEEN 1 AND 200 AND public.core_operator() IS NOT NULL
                    THEN public.core_key_id_of(public.core_operator(), r->>'group')::text END AS holder, r->>'kind' AS kind FROM public.core_declarations() x
       CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(x.value->'rights') = 'array' THEN x.value->'rights' ELSE '[]' END) r
       WHERE x.key LIKE 'account.new:%'
      UNION ALL
      SELECT split_part(x.key, ':', 2), split_part(x.key, ':', 3), x.value->>'kind' FROM public.core_declarations() x
       WHERE x.key LIKE 'account.right:%'
         AND EXISTS (SELECT 1 FROM public.core_declarations() a WHERE a.key = 'account.new:' || split_part(x.key, ':', 2)))
  SELECT count(*) FROM public.core_declared_right d
    JOIN public.link l ON l.src = d.holder AND l.dst = d.node AND l.kind = d.kind AND l.seq = d.link AND (l.until IS NULL OR l.until > now())
    LEFT JOIN public.core_creator c ON c.node = d.node
   WHERE NOT EXISTS (SELECT 1 FROM named n WHERE n.holder = d.holder::text AND n.kind = CASE d.kind WHEN 2 THEN 'see' WHEN 3 THEN 'change' END
                        AND CASE WHEN c.holder IS NOT NULL                  -- the record the entry's key names for its maker, as the pass finds it
                                 THEN public.core_space_key_id(public.core_key_id_of(c.holder, 'account-group:' || c.holder), n.k) = d.node END) $$;

-- Link names: the LinkKind records carried by the setups in force on "all"; the earliest landing names a code first. Codes 100 to 32767 but
-- 110: a name never stands for a core kind.
CREATE FUNCTION core_link_names() RETURNS TABLE (code int, name text) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (x.code) x.code, x.name FROM (
    SELECT (CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'code' ELSE e.key END) AS c,
           CASE WHEN b->>'kind' = 'LinkKind' THEN b->>'name' ELSE e.value #>> '{}' END AS name, ld.at, n.id
      FROM public.landed ld
      JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND (l.until IS NULL OR l.until > now())
      JOIN public.node n ON n.id = l.src AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b) j
      LEFT JOIN LATERAL jsonb_each(CASE WHEN j.b->>'kind' = 'LinkKinds' AND jsonb_typeof(j.b->'names') = 'object' THEN j.b->'names' END) e ON true
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND j.b->>'kind' IN ('LinkKind', 'LinkKinds')
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.node_end x WHERE x.node = n.id)) y
  CROSS JOIN LATERAL (SELECT CASE WHEN y.c ~ '^[0-9]{3,5}$' THEN y.c::int END AS code, y.name) x
  WHERE x.code BETWEEN 100 AND 32767 AND x.code <> 110 AND x.name ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'
  ORDER BY x.code, y.at, y.id $$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_declarations(), core_link_names() TO core_app;
