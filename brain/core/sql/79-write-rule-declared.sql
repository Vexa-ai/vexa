-- core/sql/79-write-rule-declared.sql · the install door for write-rule rows (seam B, 16 Dec 2026).
-- NO DATA: no row is written, the shadow still never sets an answer.
-- A package declares its own rows as GlobalDeclarations carried by its Setup, landed on "all" by install (64-declarations.sql):
--   key   write.rule:<class>:<op>:<link>:<holder>:<Kind>        value  true
--   class automation | task | connector | open | plain (never elevated); op add | end; link see | change | in (2, 3, 5);
--   holder any | self | connections (77's); dst is always own_record: the record is the caller's own, of <Kind>
-- Closed: any other write.rule key refuses the landing (b2_decl_key: the "write." namespace is the core's). <Kind> must be a Kind the
-- same setup declares (landed_kind, landed just before the declarations): a row on another package's kind refuses the whole landing
-- (23514). The rows are read only through core_write_rule_says, beside core_write_rule's own, and only while the setup is not ended and
-- still holds the kind; uninstall (the setup ended) takes them away. Widening (a new row) is the owner's words at install: pkg/hot.py
-- (WIDENS), which unattended words never cover. Enforcing stays the owner's approval (write_rules_enforce, a later change).
SET ROLE core_owner;

-- 67's key check, with write.rule:<…> added (and "write." kept the core's)
CREATE OR REPLACE FUNCTION b2_decl_key(k text) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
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
    WHEN k ~ '^erase[.]keep:[A-Za-z][A-Za-z0-9_]{0,63}$' THEN true     -- step 110: a kind whose records a person's erase keeps, unlinked
    WHEN k ~ '^web[.]host:[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$' AND length(k) <= 9 + 253 THEN true
    WHEN k ~ '^(web|account|press|core|lease|write|erase)[.]' OR k ~ '^(connect|sensor|inbox):' THEN false
  END $$;

-- 67's value check, with write.rule's added
CREATE OR REPLACE FUNCTION b2_decl_bad(k text, v jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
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
                                AND v->>'per' !~ '^record[.]facts([.]|$)')), false)   -- step 63: per, a record field path (69-find-facts.sql)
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
    WHEN k LIKE 'erase.keep:%' AND v IS DISTINCT FROM 'true'::jsonb THEN k || ' is true'
  END $$;

-- 64's landing of declarations, with the own-kind check for write.rule
CREATE OR REPLACE FUNCTION b2_land_decls(sc uuid, st uuid, nm text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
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
    -- write.rule (79-write-rule-declared.sql): a package's row names a Kind this same setup declares (landed just before, b2_land_kinds)
    IF k LIKE 'write.rule:%' AND NOT EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = sc AND lk.setup = st
                                               AND lk.kname = split_part(k, ':', 6) AND lk.fields IS NOT NULL) THEN
      RAISE EXCEPTION 'setup % declares %: a write rule names only a kind the same setup declares', nm, k USING ERRCODE = '23514';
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

-- 77's evaluator, also reading the rows packages declared
CREATE OR REPLACE FUNCTION core_write_rule_says(k integer, src uuid, d uuid, adding boolean) RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM public.core_write_row x WHERE x.class = c AND x.kind = k AND x.op = o
             UNION ALL                                        -- a package's rows: its landed write.rule declarations, while it holds the kind
             SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
              WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                              AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL) LOOP
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL
               AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me)
               AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = d AND pg_input_is_valid(n.body, 'jsonb') AND n.body::jsonb->>'kind' = w.node_kind)
               AND public.core_may_change(d)
               AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = d AND l.kind = 5 AND (l.until IS NULL OR l.until > now()))
               AND NOT EXISTS (SELECT 1 FROM public.closure cl WHERE cl.anc = d AND cl.kind = 5 AND cl.node <> cl.anc);
        WHEN 'unheld_by_connections' THEN
          b := public.core_rule_connections();
          t := d IS NOT NULL AND (b IS NULL OR NOT EXISTS (
                 SELECT 1 FROM public.link l WHERE l.src = b AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
                    AND (l.dst = d OR l.dst IN (SELECT cl.anc FROM public.closure cl WHERE cl.node = d AND cl.kind = 5))));
      END CASE;
      says := coalesce(says, false) OR (h AND t);
    END LOOP;
    RETURN says;                                              -- no rule: NULL, no opinion
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% error=%', c, k, o, SQLSTATE;
    RETURN NULL;
  END;
END$$;
