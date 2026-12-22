-- DATA, four rows' text, and comments. (1) A function keeps its comments and its messages in its stored body, so the 21 functions
-- whose comments or message text changed in core/sql are replaced here from the new files. One message changes its words
-- (b2_land_decls: "lands only with the operator's approval"); no statement a function runs, and no table, column, index, policy,
-- trigger, grant or signature changes: after this step the schema digest (deploy/bin/schemadigest) equals a fresh install's.
-- (2) Step 100 wrote a note into core_write_rule_yes.words on four rows; it now writes plain text, and a database that ran the
-- earlier step 100 gets the same text here. A row is changed only when its words are exactly the earlier note (compared by
-- sha256, so the note is not repeated here); its key and time, and every other row, stay. Nothing reads `words` to decide
-- anything (b2_land_decls looks for the key only), so nobody's access changes. Undo: none needed for (1); for (2) the earlier
-- text is in the backup taken before the step.
-- The step has no number yet (deploy/SCHEMA_PENDING; deploy/README.md, "A step with no number yet"): deploy/bin/migrate
-- refuses to run while it is pending, and deploy/bin/number-step <n> moves this file to deploy/migrations/<n>.sql.
-- from_sql: 24bebd6615f7a7b9
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION public.b2_decl_end()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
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
END$function$;

CREATE OR REPLACE FUNCTION public.b2_land()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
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
END$function$;

CREATE OR REPLACE FUNCTION public.b2_land_decls(sc uuid, st uuid, nm text)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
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
    -- B1 (81-write-rule-yes.sql): the owner's yes, in the database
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
END$function$;

CREATE OR REPLACE FUNCTION public.core_account_in(person uuid, k text, target uuid)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE me uuid := public.core_caller(); was text := current_setting('core.caller', true); why text; n uuid;
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR public.core_bounded_until() IS NOT NULL
     OR NOT (me = person OR public.core_is_operator(me)) THEN
    RAISE EXCEPTION 'only the Person, or the operator for a Person, files its account node' USING ERRCODE = '42501';
  END IF;
  why := public.core_account_in_why(person, k, target);
  IF why IS NOT NULL THEN RETURN why; END IF;
  n := public.core_space_key_id(public.core_key_id_of(person, 'account-group:' || person::text), k);
  IF EXISTS (SELECT 1 FROM public.link l WHERE l.src = n AND l.dst = target AND l.kind = 5 AND (l.until IS NULL OR l.until > now())) THEN
    RETURN 'there';
  END IF;
  BEGIN
    INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
    PERFORM set_config('core.caller', person::text, true);         -- the Person's link (link.by), as at sign-in
    PERFORM set_config('core.sweep', '1', true);                   -- link_rights: the check above stands for "change on the collection"
    INSERT INTO public.link (src, dst, kind) VALUES (n, target, 5);
    PERFORM set_config('core.sweep', '', true);
    PERFORM set_config('core.caller', coalesce(was, ''), true);
    DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  EXCEPTION WHEN OTHERS THEN                                       -- the depth trigger, a B2 check, ...: nothing written, the mark undone with it
    RETURN 'refused: ' || left(SQLERRM, 200);
  END;
  RETURN 'filed';
END$function$;

CREATE OR REPLACE FUNCTION public.core_apply_diff(mgr text, items jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
 SET jit TO 'off'
AS $function$
DECLARE me uuid := public.core_caller(); everyone CONSTANT uuid := '00000000-0000-0000-0000-000000000001';
        cur uuid; base jsonb; st uuid; landing boolean; ids uuid[]; filed uuid[] := '{}';
        r record; k record; nrev int; nbody jsonb; nended boolean; here boolean; mgrs text[]; other text; state text; unend boolean;
        ml jsonb; mg jsonb; got jsonb := '[]'; conflicts jsonb := '[]'; retire jsonb;
        adds jsonb := '[]';                           -- every link the apply adds: {src, dst, kind, key}
        misfits jsonb := '[]'; removed jsonb := '[]'; frozen jsonb := '[]'; carried text[] := '{}';
        kspec jsonb; flds text[]; oldf text[]; gone text[]; cnt bigint; vis bigint; few uuid[]; held jsonb;
        decls jsonb := '{}'; hids jsonb := '{}'; writers jsonb := '[]'; acc jsonb; unk jsonb := '[]'; setters jsonb;
        sb jsonb; nh uuid[];
        lby uuid; lists jsonb; mine uuid[]; fm text[]; lm text[]; gone_ids uuid[] := '{}'; nown uuid[] := '{}'; unowned jsonb;
        towns text[]; unread jsonb; mwhy text;
        adopted jsonb := '[]';                        -- step 106: records taken into the manager in this apply (core_apply_adoptable)
        adopt jsonb;                                  -- step 106: core_apply_adoptable's answer for one record
        headless jsonb;                               -- step 115: kind -> ids of the nodes with no head (read once per call, below)
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF mgr IS NULL OR length(mgr) NOT BETWEEN 1 AND 200 THEN RAISE EXCEPTION 'a manager is a name of 1 to 200 characters' USING ERRCODE = '22023'; END IF;
  IF jsonb_typeof(items) IS DISTINCT FROM 'array' OR jsonb_array_length(items) < 1 THEN
    RAISE EXCEPTION 'items is a list: the setup first, then the desired records' USING ERRCODE = '22023';
  END IF;
  sb := items->0->'body';
  IF jsonb_typeof(sb) IS DISTINCT FROM 'object' OR sb->>'kind' IS DISTINCT FROM 'Setup' OR sb->>'name' IS DISTINCT FROM mgr THEN
    RAISE EXCEPTION 'the setup is a Setup whose name is the manager' USING ERRCODE = '22023';
  END IF;
  towns := public.core_apply_owns(sb);
  IF towns IS NULL THEN
    RAISE EXCEPTION 'the setup''s owns is a list of at most 20,000 keys of 1 to 512 characters, none of them an id' USING ERRCODE = '22023';
  END IF;
  SELECT l.setup, l.by, jsonb_build_object('setup', l.setup, 'version', l.version, 'rev', n.rev) INTO cur, lby, base
    FROM public.landed l JOIN public.node n ON n.id = l.setup WHERE l.scope = everyone AND l.name = mgr;
  ids := ARRAY(SELECT public.core_apply_id(me, nullif(t.e->>'space', '')::uuid, t.e->>'key')
                 FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o);
  IF (SELECT count(DISTINCT u) FROM unnest(ids) u) <> cardinality(ids) THEN
    RAISE EXCEPTION 'two desired records name one node (the same key, or an alias of it)' USING ERRCODE = '22023';
  END IF;
  st := ids[1];
  landing := st IS DISTINCT FROM cur;
  -- every landed Setup's `owns` on "all", as the operator landed it: each key at its lander's own id, with the managers listing it
  SELECT coalesce(jsonb_object_agg(z.i, z.n), '{}') INTO lists FROM (
    SELECT public.core_key_id_of(ld.by, ow.v)::text AS i, jsonb_agg(DISTINCT ld.name) AS n
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
           CROSS JOIN LATERAL unnest(public.core_apply_owns(public.b2_json(s.body))) AS ow(v)
     WHERE ld.scope = everyone AND s.at <= ld.at AND public.core_apply_operator(s.by) GROUP BY 1) z;
  -- landed Setups with a list that counts for nothing: not keys, or a body written after the landing or not by the operator
  SELECT coalesce(jsonb_agg(jsonb_build_object('manager', u.name, 'why', u.why) ORDER BY u.name), '[]') INTO unread FROM (
    SELECT ld.name, CASE WHEN public.core_apply_owns(public.b2_json(s.body)) IS NULL THEN 'not keys'
                         WHEN s.at > ld.at THEN 'written after the landing' ELSE 'not written by the operator' END AS why
      FROM public.landed ld JOIN public.node s ON s.id = ld.setup
     WHERE ld.scope = everyone AND public.b2_json(s.body) ? 'owns'
       AND (public.core_apply_owns(public.b2_json(s.body)) IS NULL OR s.at > ld.at OR NOT public.core_apply_operator(s.by))) u;
  mwhy := (SELECT u->>'why' FROM jsonb_array_elements(unread) u WHERE u->>'manager' = mgr);
  IF mwhy IS NOT NULL THEN                                     -- M's own list cannot be read as landed: nothing of it is M's
    conflicts := conflicts || jsonb_build_object('why', 'list ' || mwhy, 'holder', mgr, 'id', cur);
  END IF;
  unread := coalesce((SELECT jsonb_agg(u) FROM jsonb_array_elements(unread) u WHERE u->>'manager' <> mgr), '[]');
  mine := ARRAY(SELECT j.key::uuid FROM jsonb_each(lists) j WHERE j.value ? mgr ORDER BY 1);
  IF cardinality(mine) > 0 AND lby IS DISTINCT FROM me THEN    -- M's list names ids under its lander, not the caller's
    conflicts := conflicts || jsonb_build_object('why', 'listed under another operator', 'holder', lby);
  END IF;

  -- 1. each desired record: its state, and the links and grants it names that are not there live
  FOR r IN SELECT (t.o - 1)::int AS i, t.e, ids[t.o::int] AS id FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o) ORDER BY t.o LOOP
    SELECT n.rev, public.b2_json(n.body), EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id)
      INTO nrev, nbody, nended FROM public.node n WHERE n.id = r.id;
    here := FOUND;
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    state := NULL; unend := false; adopt := NULL;
    IF NOT here THEN
      state := 'create';
    ELSIF r.i = 0 THEN                                               -- the setup: M's landed one, or a Setup named M landed nowhere
      SELECT ld.name INTO other FROM public.landed ld WHERE ld.setup = r.id AND ld.scope = everyone LIMIT 1;
      IF r.id = cur OR (other IS NULL AND nbody->>'kind' = 'Setup' AND nbody->>'name' = mgr AND public.core_may_see(r.id)) THEN
        state := 'owned';
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'id', r.id, 'holder', other,
                       'why', CASE WHEN other IS NOT NULL THEN 'another manager' WHEN public.core_may_see(r.id) THEN 'not this manager''s setup'
                                   ELSE 'hidden' END));
      END IF;
    ELSIF mgrs = ARRAY[mgr] THEN
      state := 'owned';
    ELSIF cardinality(mgrs) > 0 THEN                                 -- owned by another manager too, or only: refused, not picked
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm), 'listed_by', to_jsonb(lm),
                     'why', CASE WHEN mgr = ANY (mgrs) THEN 'more than one manager' ELSE 'moving between managers' END));
    ELSE                                                             -- in no landed Setup: a person's own, or hidden from the caller,
      adopt := CASE WHEN r.i > 0 THEN public.core_apply_adoptable(r.id, mgr, r.e->'body'->>'kind') END;   -- or (step 106) the
      IF adopt IS NOT NULL THEN                                      -- operator's alone and the manager's: taken into it here
        state := 'owned';
        adopted := adopted || (jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                     'kind', nbody->>'kind', 'rev', nrev,
                     'linked_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = r.id OR l.src = r.id)
                                            AND (l.until IS NULL OR l.until > now()) AND l.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     'facts_by_others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = r.id AND f.source <> 'core'
                                            AND f.by IS DISTINCT FROM public.core_operator() LIMIT 1000) z)),
                     -- step 108: every record under it (closure), the operator's alone (core_apply_op_written) and the rest
                     'filed_under', jsonb_build_object(
                        'operator', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                                AND public.core_apply_op_written(c.node) LIMIT 1000) z)),
                        'others', public.core_apply_capped((SELECT count(*) FROM (SELECT 1 FROM public.closure c WHERE c.anc = r.id AND c.kind = 5
                                                              AND NOT public.core_apply_op_written(c.node) LIMIT 1000) z))),
                     -- step 108: the live see and change grants on it, whoever wrote them: they carry over with it
                     'grants', (SELECT coalesce(jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END,
                                                                            'by', g.by) ORDER BY g.kind, g.src), '[]')
                                  FROM (SELECT l.src, l.kind, l.by FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                          AND (l.until IS NULL OR l.until > now()) ORDER BY l.kind, l.src LIMIT 1000) g),
                     'grants_capped', CASE WHEN (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE l.dst = r.id AND l.kind BETWEEN 2 AND 3
                                                   AND (l.until IS NULL OR l.until > now()) LIMIT 1000) z) >= 1000 THEN true END))
                     || adopt);
      ELSE
        conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('key', r.e->>'key', 'space', r.e->>'space', 'id', r.id,
                       'why', CASE WHEN public.core_may_see(r.id) THEN 'in no setup' ELSE 'hidden' END));
      END IF;
    END IF;
    CONTINUE WHEN state IS NULL;
    IF state = 'owned' THEN
      unend := nended;
      state := CASE WHEN nbody IS NOT DISTINCT FROM r.e->'body' AND adopt IS NULL THEN 'same' ELSE 'edit' END;   -- step 106: an
                                                     -- adopted record is an edit, even of the same body: its rev is checked as it is written
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'dst', y.dst) ORDER BY y.kind, y.dst), '[]') INTO ml
      FROM (SELECT DISTINCT (le->>'kind')::smallint AS kind,
                   coalesce(nullif(le->>'dst', '')::uuid, public.core_apply_id(me, nullif(le->>'dst_space', '')::uuid, le->>'dst_key')) AS dst
              FROM jsonb_array_elements(coalesce(r.e->'links', '[]')) le) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = y.dst AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    SELECT coalesce(jsonb_agg(jsonb_build_object('kind', y.kind, 'holder', y.holder) ORDER BY y.kind, y.holder), '[]') INTO mg
      FROM (SELECT DISTINCT (ge->>'kind')::smallint AS kind,
                   coalesce(nullif(ge->>'holder', '')::uuid, public.core_apply_id(me, nullif(ge->>'holder_space', '')::uuid, ge->>'holder_key')) AS holder
              FROM jsonb_array_elements(coalesce(r.e->'grants', '[]')) ge) y
     WHERE NOT here OR NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = y.holder AND l.dst = r.id AND l.kind = y.kind
                                     AND (l.until IS NULL OR l.until > now()));
    adds := adds || coalesce((SELECT jsonb_agg(jsonb_build_object('src', r.id, 'dst', x->'dst', 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(ml) x), '[]')
                       || coalesce((SELECT jsonb_agg(jsonb_build_object('src', x->'holder', 'dst', r.id, 'kind', x->'kind', 'key', r.e->>'key'))
                                      FROM jsonb_array_elements(mg) x), '[]');
    IF r.i > 0 AND (EXISTS (SELECT 1 FROM jsonb_array_elements(ml) x WHERE (x->>'kind')::int = 5 AND (x->>'dst')::uuid = st)
                    OR (here AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.id AND l.dst = st AND l.kind = 5))) THEN
      filed := filed || r.id;                                        -- carried by the target setup once the apply is written
    END IF;
    got := got || jsonb_build_object('i', r.i, 'id', r.id, 'state', state, 'unend', unend, 'rev', nrev,
                                       'kind', r.e->'body'->>'kind', 'links', ml, 'grants', mg);
  END LOOP;
  -- 2. retire: what M owns (filed in its landed setup, or on its list) and the set no longer names; one another manager owns too is
  --    a conflict (apply closes no other manager's record)
  FOR r IN SELECT x.id FROM (SELECT l.src AS id FROM public.link l WHERE cur IS NOT NULL AND l.dst = cur AND l.kind = 5
                             UNION SELECT u FROM unnest(mine) u) x
            WHERE x.id <> ALL (ids) AND EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.id)
              AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = x.id) ORDER BY x.id LOOP
    fm := ARRAY(SELECT DISTINCT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                 WHERE l.src = r.id AND l.kind = 5 ORDER BY 1);
    lm := ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(r.id::text), '[]')) ORDER BY 1);
    mgrs := ARRAY(SELECT DISTINCT u FROM unnest(fm || lm) u ORDER BY 1);
    IF mgrs = ARRAY[mgr] THEN
      gone_ids := gone_ids || r.id;
    ELSE
      conflicts := conflicts || jsonb_strip_nulls(jsonb_build_object('id', r.id, 'holder', to_jsonb(mgrs), 'filed_in', to_jsonb(fm),
                     'listed_by', to_jsonb(lm), 'why', 'more than one manager',
                     'key', (SELECT f.body->>'key' FROM public.fact f WHERE f.node = r.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1)));
    END IF;
  END LOOP;
  -- the target setup's own list, once landed: a key another manager holds is a conflict now, not a second holder later
  IF landing THEN
    FOR k IN SELECT t.v AS key, public.core_key_id_of(me, t.v) AS id FROM unnest(towns) AS t(v) ORDER BY 1 LOOP
      nown := nown || k.id;
      mgrs := array_remove(ARRAY(SELECT DISTINCT u FROM unnest(
                ARRAY(SELECT ld.name FROM public.link l JOIN public.landed ld ON ld.setup = l.dst AND ld.scope = everyone
                       WHERE l.src = k.id AND l.kind = 5)
                || ARRAY(SELECT jsonb_array_elements_text(coalesce(lists->(k.id::text), '[]')))) u ORDER BY 1), mgr);
      IF cardinality(mgrs) > 0 THEN
        conflicts := conflicts || jsonb_build_object('key', k.key, 'id', k.id, 'holder', to_jsonb(mgrs), 'why', 'moving between managers');
      END IF;
    END LOOP;
  ELSE
    nown := mine;
  END IF;
  IF jsonb_array_length(conflicts) > 0 THEN
    RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', conflicts);
  END IF;
  -- desired records the manager will not own once this is written (in no list and not filed in the target): the next apply finds
  -- them in no setup, a conflict
  unowned := coalesce((SELECT jsonb_agg(t.e->>'key' ORDER BY t.o) FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                        WHERE t.o > 1 AND ids[t.o::int] <> ALL (filed) AND ids[t.o::int] <> ALL (nown)), '[]');

  -- retire facts, for what step 2 found M alone owns
  SELECT coalesce(jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
           'id', x.id, 'key', x.ck->>'key', 'space', x.ck->>'space', 'kind', x.kind,
           'edited_by_others', EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                                         AND NOT public.core_apply_operator(f.by)),
           'linked_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.link l WHERE (l.dst = x.id OR l.src = x.id)
                                  AND (l.until IS NULL OR l.until > now()) AND NOT public.core_apply_operator(l.by) LIMIT 1000) z),
           'facts_by_others', (SELECT count(*) FROM (SELECT 1 FROM public.fact f WHERE f.node = x.id AND f.source <> 'core'
                                  AND NOT public.core_apply_operator(f.by) LIMIT 1000) z))) ORDER BY x.id), '[]') INTO retire
    FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind,
                 (SELECT f.body FROM public.fact f WHERE f.node = n.id AND f.source = 'core' AND f.body->>'op' = 'node.create' LIMIT 1) AS ck
            FROM public.node n WHERE n.id = ANY (gone_ids)) x;

  -- 3. what the landing alters (only when a setup other than M's landed one is landed): kinds, declarations, held ids
  IF landing THEN
    -- The nodes with no head (written before step 103) are read once a call, before the first kind whose records are needed, and their ids
    -- kept by kind (step 115). A kind then reads its own records only. Both loops share the same snapshot.
    FOR k IN SELECT e->'body' AS b, e->'body'->>'name' AS name, e->'body'->>'shape' AS shape
               FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
              WHERE t.o > 1 AND e->'body'->>'kind' = 'Kind' AND e->'body'->>'name' IS NOT NULL AND ids[t.o::int] = ANY (filed)
              ORDER BY 2 LOOP
      carried := carried || k.name;
      IF k.shape = 'Kind/2' THEN
        kspec := k.b - 'kind' - 'name' - 'shape' - 'mode';
        flds := ARRAY(SELECT jsonb_object_keys(CASE WHEN jsonb_typeof(k.b->'fields') = 'object' THEN k.b->'fields' ELSE '{}' END));
      ELSE
        kspec := NULL;
        flds := ARRAY(SELECT jsonb_array_elements_text(CASE WHEN jsonb_typeof(k.b->'fields') = 'array' THEN k.b->'fields' ELSE '[]' END));
      END IF;
      SELECT lk.fields INTO oldf FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name;
      CONTINUE WHEN FOUND AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = everyone AND lk.kname = k.name AND NOT lk.frozen
                                        AND lk.fields IS NOT DISTINCT FROM flds AND lk.spec IS NOT DISTINCT FROM kspec
                                        AND lk.mode = CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      IF headless IS NULL THEN
        headless := coalesce((SELECT jsonb_object_agg(x.kind, x.ids)
                                FROM (SELECT y.kind, jsonb_agg(y.id) AS ids
                                        FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind FROM public.node n
                                               WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) y
                                       WHERE y.kind IS NOT NULL GROUP BY y.kind) x), '{}');
      END IF;
      -- b2_land_kinds' check, record by record (OFFSET 0 keeps the parse inside the read)
      SELECT count(*), count(*) FILTER (WHERE public.core_may_see(x.id)), (array_agg(x.id ORDER BY x.id) FILTER (WHERE public.core_may_see(x.id)))[1:5]
        INTO cnt, vis, few
        FROM (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE strpos(n.body, k.name) > 0
                 AND n.id IN (SELECT i::uuid FROM jsonb_array_elements_text(headless->k.name) i) OFFSET 0) x
       WHERE x.b->>'kind' = k.name
         AND (CASE WHEN kspec IS NOT NULL THEN cardinality(public.b2_shape(x.b, kspec, x.b)) > 0 ELSE false END
              OR EXISTS (SELECT 1 FROM jsonb_object_keys(x.b) f WHERE f NOT IN ('kind', 'shape') AND f <> ALL (flds)));
      IF cnt > 0 THEN
        misfits := misfits || jsonb_build_object('kind', k.name, 'nodes', cnt, 'visible', vis, 'first', to_jsonb(coalesce(few, '{}')),
                     'mode', CASE WHEN k.shape = 'Kind/2' THEN coalesce(k.b->>'mode', 'warn') ELSE 'refuse' END);
      END IF;
      gone := ARRAY(SELECT u FROM unnest(coalesce(oldf, '{}')) u WHERE u <> ALL (flds) ORDER BY u);
      IF cardinality(gone) > 0 THEN
        SELECT coalesce(jsonb_object_agg(g.f, g.c), '{}') INTO held FROM (
          SELECT u AS f, count(*) FILTER (WHERE coalesce(jsonb_typeof(x.b->u), 'null') <> 'null') AS c
            FROM unnest(gone) u CROSS JOIN (SELECT n.id, public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT n.id, public.b2_json(n.body) FROM public.node n WHERE strpos(n.body, k.name) > 0
                 AND n.id IN (SELECT i::uuid FROM jsonb_array_elements_text(headless->k.name) i) OFFSET 0) x
           WHERE x.b->>'kind' = k.name GROUP BY u) g WHERE g.c > 0;
        IF held <> '{}' THEN removed := removed || jsonb_build_object('kind', k.name, 'fields', held); END IF;
      END IF;
    END LOOP;
    -- the older setup's kinds this one does not carry again are frozen at the landing: their records stay readable, not writable
    FOR k IN SELECT lk.kname AS name FROM public.landed_kind lk
              WHERE cur IS NOT NULL AND lk.scope = everyone AND lk.setup = cur AND lk.fields IS NOT NULL AND lk.kname <> ALL (carried)
              ORDER BY 1 LOOP
      IF headless IS NULL THEN
        headless := coalesce((SELECT jsonb_object_agg(x.kind, x.ids)
                                FROM (SELECT y.kind, jsonb_agg(y.id) AS ids
                                        FROM (SELECT n.id, public.b2_json(n.body)->>'kind' AS kind FROM public.node n
                                               WHERE NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = n.id) OFFSET 0) y
                                       WHERE y.kind IS NOT NULL GROUP BY y.kind) x), '{}');
      END IF;
      SELECT count(*) INTO cnt FROM (SELECT public.b2_json(n.body) AS b FROM public.node n WHERE n.id IN (SELECT h.node FROM public.node_head h WHERE h.kind = k.name)
               UNION ALL SELECT public.b2_json(n.body) FROM public.node n WHERE strpos(n.body, k.name) > 0
                 AND n.id IN (SELECT i::uuid FROM jsonb_array_elements_text(headless->k.name) i) OFFSET 0) x
       WHERE x.b->>'kind' = k.name;
      frozen := frozen || jsonb_build_object('kind', k.name, 'nodes', cnt);
    END LOOP;
    -- declarations the landing alters: the GlobalDeclarations the target setup carries (keys the core reads) against landed_decl
    WITH nw AS (SELECT DISTINCT ON (e->'body'->>'key') e->'body'->>'key' AS key, e->'body'->'value' AS value
                  FROM jsonb_array_elements(items) WITH ORDINALITY t(e, o)
                 WHERE t.o > 1 AND e->'body'->>'kind' = 'GlobalDeclaration' AND jsonb_typeof(e->'body'->'key') = 'string'
                   AND ids[t.o::int] = ANY (filed) AND public.b2_decl_key(e->'body'->>'key') IS NOT NULL ORDER BY e->'body'->>'key'),
         od AS (SELECT d.key, d.value FROM public.landed_decl d WHERE d.name = mgr)
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw WHERE nw.key NOT IN (SELECT od.key FROM od)), '[]'),
             'changed', coalesce((SELECT jsonb_agg(nw.key ORDER BY nw.key) FROM nw JOIN od ON od.key = nw.key WHERE od.value IS DISTINCT FROM nw.value), '[]'),
             'removed', coalesce((SELECT jsonb_agg(od.key ORDER BY od.key) FROM od WHERE od.key NOT IN (SELECT nw.key FROM nw)), '[]'))
      INTO decls;
    -- held ids the landing alters: the target setup's list against landed_hold
    nh := CASE WHEN jsonb_typeof(sb->'holds') = 'array' THEN ARRAY(SELECT h::uuid FROM jsonb_array_elements_text(sb->'holds') h
                                                                     WHERE h ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') ELSE '{}' END;
    SELECT jsonb_build_object(
             'added', coalesce((SELECT jsonb_agg(u ORDER BY u) FROM unnest(nh) u WHERE u NOT IN (SELECT x.id FROM public.landed_hold x WHERE x.name = mgr)), '[]'),
             'removed', coalesce((SELECT jsonb_agg(x.id ORDER BY x.id) FROM public.landed_hold x WHERE x.name = mgr AND x.id <> ALL (nh)), '[]'))
      INTO hids;
    writers := coalesce((SELECT jsonb_agg(v ORDER BY v) FROM (SELECT jsonb_array_elements_text(decls->'added') v
                                                               UNION SELECT jsonb_array_elements_text(decls->'changed')) w
                          WHERE v LIKE 'write.rule:%'), '[]');
  END IF;

  -- 4. access: every grant, membership and filing the apply adds, links reaching outside the set, and what the core cannot judge
  SELECT jsonb_build_object(
    'grants', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'node', p->'dst', 'kind', CASE WHEN (p->>'kind')::int = 2 THEN 'see' ELSE 'change' END,
                                                             'holder', p->'src') ORDER BY p->>'key', p->>'kind', p->>'src')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int IN (2, 3)), '[]'),
    'members', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'group', p->'dst') ORDER BY p->>'key', p->>'dst')
                           FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 1), '[]'),
    -- a filing puts the node under the grants on its new collection and that collection's own: those it did not have before
    'filings', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'into', p->'dst', 'inherits', coalesce((
                             SELECT jsonb_agg(jsonb_build_object('holder', g.src, 'kind', CASE WHEN g.kind = 2 THEN 'see' ELSE 'change' END)
                                              ORDER BY g.src, g.kind)
                               FROM (SELECT a.src, a.kind FROM public.core_apply_reach((p->>'dst')::uuid) a
                                     UNION SELECT (q->>'src')::uuid, (q->>'kind')::smallint FROM jsonb_array_elements(adds) q
                                      WHERE (q->>'kind')::int IN (2, 3) AND q->>'dst' = p->>'dst'
                                     EXCEPT SELECT b.src, b.kind FROM public.core_apply_reach((p->>'src')::uuid) b) g), '[]'))
                           ORDER BY p->>'key', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int = 5), '[]'),
    'outside', coalesce((SELECT jsonb_agg(jsonb_build_object('key', p->>'key', 'kind', p->'kind', 'dst', p->'dst') ORDER BY p->>'key', p->>'kind', p->>'dst')
                          FROM jsonb_array_elements(adds) p WHERE (p->>'kind')::int NOT IN (2, 3) AND (p->>'dst')::uuid <> ALL (ids)), '[]'))
    INTO acc;
  -- what the core cannot judge here: altered declarations and held ids (they decide doors, sign-in and writers), link kinds whose
  -- meaning the walls read (same-as, owned_by, keeps), and records of the core's own access kinds (people, identities, credentials,
  -- invites, sign-in pairs, groups, grants, connections) written or retired
  IF decls <> '{}' AND (jsonb_array_length(decls->'added') + jsonb_array_length(decls->'changed') + jsonb_array_length(decls->'removed')) > 0 THEN
    unk := unk || to_jsonb('declarations altered'::text);
  END IF;
  IF hids <> '{}' AND (jsonb_array_length(hids->'added') + jsonb_array_length(hids->'removed')) > 0 THEN
    unk := unk || to_jsonb('held ids altered'::text);
  END IF;
  IF jsonb_array_length(unread) > 0 THEN                       -- what another manager owns by its list is not known: one may move here
    unk := unk || to_jsonb('lists unreadable'::text);
  END IF;
  unk := unk || coalesce((SELECT jsonb_agg(DISTINCT 'link kind ' || (p->>'kind')) FROM jsonb_array_elements(adds) p
                                   WHERE (p->>'kind')::int IN (4, 6, 7)), '[]')
                     || coalesce((SELECT jsonb_agg(DISTINCT 'a ' || x.kind || ' record written or retired') FROM (
                                    SELECT w->>'kind' AS kind FROM jsonb_array_elements(got) w WHERE w->>'state' IN ('create', 'edit') OR (w->>'unend')::boolean
                                    UNION SELECT w->>'kind' FROM jsonb_array_elements(retire) w) x
                                   WHERE x.kind IN ('Person', 'PersonIdentity', 'Identity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant',
                                                    'Connection')), '[]');
  -- holders other than the operator of change on M's setup (the landed one and the target), directly or through a collection it is in,
  -- or granted change on it by this apply: such a holder could file records into it, and so claim them for M
  SELECT coalesce(jsonb_agg(DISTINCT jsonb_build_object('setup', s.id, 'holder', s.holder)), '[]') INTO setters FROM (
    SELECT x AS id, a.src AS holder FROM unnest(ARRAY[cur, st]) x CROSS JOIN LATERAL public.core_apply_reach(x) a
     WHERE x IS NOT NULL AND a.kind = 3 AND NOT public.core_apply_operator(a.src)
    UNION SELECT (p->>'dst')::uuid, (p->>'src')::uuid FROM jsonb_array_elements(adds) p
     WHERE (p->>'kind')::int = 3 AND (p->>'dst')::uuid = st AND NOT public.core_apply_operator((p->>'src')::uuid)) s;
  RETURN jsonb_build_object('base', base, 'setup', st, 'landing', landing, 'conflicts', '[]'::jsonb, 'items', got, 'retire', retire,
    'facts', jsonb_build_object('adopted', adopted, 'unowned_after', unowned, 'lists_unreadable', unread, 'misfits', misfits, 'removed_fields', removed, 'frozen', frozen, 'declarations', decls, 'held_ids', hids,
                                'writers', writers, 'retired_touched', coalesce((SELECT jsonb_agg(w ORDER BY w->>'id') FROM jsonb_array_elements(retire) w
                                   WHERE (w->>'edited_by_others')::boolean OR (w->>'linked_by_others')::int > 0 OR (w->>'facts_by_others')::int > 0), '[]'),
                                'access', acc || jsonb_build_object('unknown', unk, 'setup_changed_by', setters)));
END$function$;

CREATE OR REPLACE FUNCTION public.core_done(item uuid, lease uuid, result jsonb)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  -- a lease is the claimer's alone (step 11, found by an independent run): its id is readable by anyone who sees the item,
  -- so knowing it proves nothing; the lease fact's writer must be the caller
  IF (SELECT f.by FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$function$;

CREATE OR REPLACE FUNCTION public.core_end_cascade(lim integer)
 RETURNS integer
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE d record; nall int; nended int; src_end bigint; seen int := 0; ef bigint; lost boolean;
BEGIN
  IF public.core_worker() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_worker() THEN
    RAISE EXCEPTION 'the cascade is run by the worker only' USING ERRCODE = '42501'; END IF;
  FOR d IN DELETE FROM public.core_carry q WHERE q.node IN
             (SELECT c.node FROM public.core_carry c WHERE cardinality(public.core_restricted(c.node)) = 0   -- a held node is not taken (C9)
                 AND public.b2_landed_all(c.node) IS NULL                  -- nor the setup "all"'s landing names: the operator's act (step 76)
               ORDER BY c.at LIMIT greatest(coalesce(lim, 1), 1) FOR UPDATE SKIP LOCKED) RETURNING q.node LOOP
    seen := seen + 1;
    PERFORM 1 FROM public.node WHERE id = d.node FOR NO KEY UPDATE;          -- as core_unend (C10): one writer of this node's end at a time
    SELECT e.fact INTO ef FROM public.node_end e WHERE e.node = d.node;
    IF FOUND THEN                                       -- ended: it comes back when it ended down its owner link and an owner of it is
      IF EXISTS (SELECT 1 FROM public.fact f            -- live again (decision 35: any one owner back is enough)
                  WHERE f.node = d.node AND f.id = ef AND f.source = 'core' AND f.body->>'op' = 'node.end' AND f.body->>'reason' = 'owner')
         AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = d.node AND l.kind = 6
                      AND NOT EXISTS (SELECT 1 FROM public.node_end o WHERE o.node = l.dst)) THEN
        PERFORM public.core_end_rec(d.node, 'node.unend', jsonb_build_object('reason', 'owner', 'undoes', ef, 'because', NULL));
      END IF;                                           -- node_end_keep deletes its node_end entry (C10), whose AFTER DELETE queues its own dependents (decision 35)
      CONTINUE;
    END IF;
    SELECT count(*), count(e.node), max(e.fact) INTO nall, nended, src_end
      FROM public.link l LEFT JOIN public.node_end e ON e.node = l.dst WHERE l.src = d.node AND l.kind = 6;
    -- "lost": an owner.lost fact with no later kind-6 link record from this node and no later undo on it
    lost := EXISTS (SELECT 1 FROM public.fact f WHERE f.node = d.node AND f.source = 'core' AND f.body->>'op' = 'owner.lost'
                      AND NOT EXISTS (SELECT 1 FROM public.fact g WHERE g.node = d.node AND g.id > f.id AND g.source = 'core'
                                        AND ((g.body->>'side' = 'src' AND g.body->>'kind' = '6' AND g.body->>'op' IN ('link.add', 'link.remove'))
                                             OR g.body->>'op' = 'node.unend')));
    CONTINUE WHEN nended < nall OR (nall = 0 AND NOT lost);        -- a live owner left, or it never had one: it lives (C1)
    PERFORM public.core_end_do(d.node, 'owner', src_end);          -- its node_end insert queues its own dependents: the next batch
  END LOOP;
  RETURN seen;
END$function$;

CREATE OR REPLACE FUNCTION public.core_erase_self(act_hash text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
  op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: «all» keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = me AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> me;

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> me AND s.src <> op AND s.src <> ALL (mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = me AND l.dst = n AND l.kind = 3)));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> me AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND o.src <> me AND o.src <> ALL (mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> me AND s.src <> op AND s.src <> ALL (mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as step 80 reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing.
  t := ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.tool_session WHERE caller = me OR open_node = ANY (t);   -- step 49: its sessions, and any with an erased node open
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$function$;

CREATE OR REPLACE FUNCTION public.core_landed_tools()
 RETURNS TABLE(tid uuid, body text, rev integer, sid uuid, landed_seq bigint, tv boolean)
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid))
  SELECT t.id, t.body, t.rev, s.id, min(g.seq), coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst   -- the current version on that scope only
    JOIN public.node s ON s.id = g.dst JOIN public.link l ON l.dst = s.id AND l.kind = 5 JOIN public.node t ON t.id = l.src
   WHERE g.kind = 110 AND g.src = ANY (public.core_groups())   -- the caller, its groups and "all"; none once it has ended (C16)
     AND t.body LIKE '%"Tool"%'
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
     AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = s.id)
   GROUP BY t.id, t.body, t.rev, s.id, t.by
$function$;

CREATE OR REPLACE FUNCTION public.core_lapse_seen(n uuid, b jsonb)
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
  SELECT coalesce(b->>'op' = 'link.until' AND (b->>'lapsed')::boolean AND CASE b->>'side'
    WHEN 'src' THEN n = ANY (public.core_groups())
                    AND n <> '00000000-0000-0000-0000-000000000001'::uuid                         -- N1: never a half on "all"'s node
    WHEN 'dst' THEN EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = (b->>'kind')::smallint
                               AND l.until = (b->>'until')::timestamptz AND l.src = ANY (public.core_groups())
                               AND l.src <> '00000000-0000-0000-0000-000000000001'::uuid   -- N1: "all"'s lapsed grant, its node-side half stays change-only
                               AND EXISTS (SELECT 1 FROM public.fact y WHERE y.node = l.src AND y.source = 'core'   -- the grant's own lapse:
                                             AND y.body @> jsonb_build_object('side', 'src', 'lid', b->'lid')))      -- its src half, same lid
    ELSE false END, false)
$function$;

CREATE OR REPLACE FUNCTION public.core_link_list(x uuid, lk integer, ek text[], la_dir text, la_kind smallint, la_id uuid, lim integer, ended boolean)
 RETURNS TABLE(id uuid, kind smallint, dir text, until timestamp with time zone, by uuid, at timestamp with time zone, readable boolean)
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
 SET jit TO 'off'
AS $function$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; chx boolean; d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  SELECT a.chg INTO chx FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$function$;

CREATE OR REPLACE FUNCTION public.core_link_win(x uuid, chx boolean, me uuid, g uuid[], lk integer, ek text[], la_dir text, la_kind smallint, la_id uuid, lim integer, ended boolean)
 RETURNS TABLE(id uuid, kind smallint, dir text, until timestamp with time zone, by uuid, at timestamp with time zone, readable boolean)
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
 SET jit TO 'off'
 SET plan_cache_mode TO 'force_generic_plan'
AS $function$
#variable_conflict use_column
DECLARE d text; ak smallint; ai uuid; chunk int; n int := 0;
        ids uuid[]; ks smallint[]; us timestamptz[]; bs uuid[]; ats timestamptz[]; sid uuid[]; cid uuid[];
        ri uuid[]; rk smallint[]; rt timestamptz[]; rb uuid[]; ra timestamptz[]; rr boolean[];
BEGIN
  IF me IS NULL OR x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  IF la_dir IS NOT NULL AND (la_dir NOT IN ('in', 'out') OR la_kind IS NULL OR la_id IS NULL) THEN RETURN; END IF;
  FOREACH d IN ARRAY ARRAY['out', 'in'] LOOP
    IF la_dir = 'in' AND d = 'out' THEN CONTINUE; END IF;
    IF la_dir = d THEN ak := la_kind; ai := la_id; ELSE ak := NULL; ai := NULL; END IF;
    chunk := greatest(2 * least(lim, 10000), 64);
    LOOP
      IF d = 'out' THEN
        SELECT array_agg(c.dst ORDER BY c.kind, c.dst), array_agg(c.kind ORDER BY c.kind, c.dst), array_agg(c.until ORDER BY c.kind, c.dst),
               array_agg(c.by ORDER BY c.kind, c.dst), array_agg(c.at ORDER BY c.kind, c.dst) INTO ids, ks, us, bs, ats
          FROM (SELECT l.dst, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.src = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.dst) > (ak, ai))
                 ORDER BY l.kind, l.dst LIMIT chunk) c;
      ELSE
        SELECT array_agg(c.src ORDER BY c.kind, c.src), array_agg(c.kind ORDER BY c.kind, c.src), array_agg(c.until ORDER BY c.kind, c.src),
               array_agg(c.by ORDER BY c.kind, c.src), array_agg(c.at ORDER BY c.kind, c.src) INTO ids, ks, us, bs, ats
          FROM (SELECT l.src, l.kind, l.until, l.by, l.at FROM public.link l
                 WHERE l.dst = x AND (CASE WHEN lk IS NULL THEN l.kind >= 100 ELSE l.kind = lk END)
                   AND (ended OR l.kind NOT IN (2, 3) OR l.until IS NULL OR l.until > now())
                   AND (ak IS NULL OR (l.kind, l.src) > (ak, ai))
                 ORDER BY l.kind, l.src LIMIT chunk) c;
      END IF;
      EXIT WHEN ids IS NULL;
      SELECT array_agg(a.id), array_agg(a.id) FILTER (WHERE a.chg) INTO sid, cid FROM public.core_access(ids) a;
      SELECT array_agg(w.i ORDER BY w.o), array_agg(w.k ORDER BY w.o), array_agg(w.t ORDER BY w.o), array_agg(w.b ORDER BY w.o),
             array_agg(w.a ORDER BY w.o), array_agg(w.r ORDER BY w.o) INTO ri, rk, rt, rb, ra, rr
        FROM (SELECT v.* FROM (SELECT u.*, u.i IN (SELECT s FROM unnest(sid) s) AS r
                                 FROM unnest(ids, ks, us, bs, ats) WITH ORDINALITY AS u(i, k, t, b, a, o)) v
               WHERE (v.r                                                                                                -- (c)
                      OR (v.k IN (2, 3) AND (v.t IS NULL OR v.t > now()) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = ANY (g))   -- (a)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN x ELSE v.i END) = me)                         -- (b)
                      OR (v.k IN (1, 2, 3, 5) AND (CASE WHEN d = 'out' THEN v.i IN (SELECT s FROM unnest(cid) s) ELSE chx END))   -- (d)
                      OR (v.k = 110 AND d = 'in' AND v.i = '00000000-0000-0000-0000-000000000001'::uuid))   -- (e) landed on "all"
                 AND (ek IS NULL OR (v.r AND (SELECT CASE WHEN left(ltrim(e.body), 1) = '{' AND pg_input_is_valid(e.body, 'jsonb')
                                                          THEN e.body::jsonb->>'kind' END FROM public.node e WHERE e.id = v.i) = ANY (ek)))
               ORDER BY v.o LIMIT lim - n) w;
      IF ri IS NOT NULL THEN
        RETURN QUERY SELECT w.i, w.k, d, w.t, w.b, w.a, w.r FROM unnest(ri, rk, rt, rb, ra, rr) WITH ORDINALITY AS w(i, k, t, b, a, r, o) ORDER BY w.o;
        n := n + cardinality(ri);
      END IF;
      IF n >= lim THEN RETURN; END IF;
      EXIT WHEN cardinality(ids) < chunk;
      ak := ks[cardinality(ks)]; ai := ids[cardinality(ids)];
      chunk := least(chunk * 4, 20000);
    END LOOP;
  END LOOP;
END$function$;

CREATE OR REPLACE FUNCTION public.core_setting_set(k text, v jsonb)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE was jsonb;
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
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    SELECT s.value INTO was FROM public.core_setting s WHERE s.key = k FOR UPDATE;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  IF k = 'write_rules_enforce' AND public.core_operator_group() IS NOT NULL THEN   -- write-brake: who set it, before and after
    INSERT INTO public.fact (node, body, source) VALUES (public.core_operator_group(), jsonb_build_object('kind', 'WriteRulesEnforce',
      'op', 'set', 'before', coalesce(was, '[]'::jsonb), 'after', v), 'core:write-rules');
  END IF;
END$function$;

CREATE OR REPLACE FUNCTION public.core_walk_step(x uuid, k smallint, outward boolean, after uuid, lim integer, cap integer)
 RETURNS TABLE(node uuid, seen boolean, more boolean)
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
 SET plan_cache_mode TO 'force_generic_plan'
AS $function$                                      -- many rows, took the dst-first index for "all"'s range read (A17 100k: every grant in range)
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid; c int := greatest(least(coalesce(cap, 2000), 20000), 1);
        lo uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'::uuid); n int; nc int; nl int; ca uuid[]; aa uuid[];
        mn uuid; mx uuid; hi uuid; cut boolean := false;
        allid constant uuid := '00000000-0000-0000-0000-000000000001';
        bound constant int := 2000;   -- fixed: the own-side candidate count the grant-driven path may walk
BEGIN
  IF me IS NULL THEN RETURN; END IF;
  IF outward THEN SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT c + 1) s;
  ELSE            SELECT count(*) INTO n FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT c + 1) s; END IF;
  IF n > c THEN
    WITH g AS MATERIALIZED (SELECT me AS id UNION SELECT cl.anc FROM public.closure cl WHERE cl.node = me AND cl.kind = 1),
    gc AS MATERIALIZED (SELECT id FROM g UNION SELECT allid),
    cand AS (SELECT x.id FROM g CROSS JOIN LATERAL (SELECT a.dst AS id FROM public.link_grant a   -- per holder on link_grant_list:
               WHERE (a.src, a.dst) > (g.id, lo) AND a.src = g.id AND (a.until IS NULL OR a.until > now())) x   -- a join seq-scanned every grant (A17 100k)
             UNION ALL SELECT cl.node FROM public.cgrant cg JOIN gc ON cg.src = gc.id JOIN public.closure cl ON cl.anc = cg.dst AND cl.kind = 5 AND cl.node > lo
              WHERE EXISTS (SELECT 1 FROM public.link_grant a WHERE a.src = cg.src AND a.kind = cg.kind AND a.dst = cg.dst AND (a.until IS NULL OR a.until > now()) OFFSET 0))
    SELECT array_agg(DISTINCT q.id), count(*) INTO ca, nc FROM (SELECT id FROM cand LIMIT bound + 1) q;   -- UNION ALL: an upper bound
    IF nc <= bound THEN   -- fewer own candidates than links? count x's links only up to nc + 1
      IF outward THEN SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo LIMIT nc + 1) s;
      ELSE            SELECT count(*) INTO nl FROM (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo LIMIT nc + 1) s; END IF;
    END IF;
    IF nc <= bound AND nl > nc THEN
      ca := coalesce(ca, '{}');
      -- "all"'s part: only ids inside x's link range after lo, in id order, at most c per call
      IF outward THEN
        SELECT l.dst INTO mn FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT 1;
        SELECT l.dst INTO mx FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst DESC LIMIT 1;
      ELSE
        SELECT l.src INTO mn FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT 1;
        SELECT l.src INTO mx FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src DESC LIMIT 1;
      END IF;
      aa := ARRAY(SELECT a.dst FROM public.link_grant a   -- the row bound only link_grant_list (src, dst) serves, with src = and the
                    WHERE (a.src, a.dst) >= (allid, mn) AND a.src = allid AND a.dst <= mx   -- upper bound as its stop keys; plain dst bounds
                    AND (a.until IS NULL OR a.until > now()) ORDER BY a.src, a.dst LIMIT c + 1);   -- took the dst-first index (A17 100k)
      IF cardinality(aa) > c THEN cut := true; hi := aa[c]; aa := aa[1:c]; END IF;
      IF outward THEN
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)   -- linked first: core_may_see only on
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst = u.id LIMIT 1) e   -- x's links; one probe each
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      ELSE
        RETURN QUERY WITH m AS MATERIALIZED (SELECT DISTINCT u.id FROM unnest(ca || aa) u(id)
                       CROSS JOIN LATERAL (SELECT 1 FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src = u.id LIMIT 1) e
                       WHERE hi IS NULL OR u.id <= hi),
          v AS (SELECT m.id FROM m WHERE public.core_may_see(m.id))
          SELECT w.id, w.s, cut FROM (SELECT v.id, true AS s FROM v
                                      UNION ALL SELECT hi, false WHERE cut AND NOT EXISTS (SELECT 1 FROM v WHERE v.id = hi)) w ORDER BY w.id;
      END IF;
      RETURN;
    END IF;
  END IF;
  IF outward THEN
    RETURN QUERY SELECT s.dst, public.core_may_see(s.dst), n > c FROM (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = k AND l.dst > lo ORDER BY l.dst LIMIT c) s ORDER BY s.dst;
  ELSE
    RETURN QUERY SELECT s.src, public.core_may_see(s.src), n > c FROM (SELECT l.src FROM public.link l WHERE l.dst = x AND l.kind = k AND l.src > lo ORDER BY l.src LIMIT c) s ORDER BY s.src;
  END IF;
END$function$;

CREATE OR REPLACE FUNCTION public.core_write_enforce_off(classes text[], reason text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE known text[] := ARRAY['automation', 'task', 'elevated', 'connector', 'open', 'plain']; me uuid := public.core_caller();
        cur jsonb; nxt jsonb; x text; g uuid;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN       -- a member of the operator's group (its agents act for one)
    RAISE EXCEPTION 'only the operator''s group, or a session acting for one of its members, takes a class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF public.core_bounded_until() IS NOT NULL THEN                -- a bounded caller (a task) never brakes (B1, 33-bounded.sql)
    RAISE EXCEPTION 'a bounded session takes no class off write_rules_enforce' USING ERRCODE = '42501';
  END IF;
  IF classes IS NULL OR cardinality(classes) NOT BETWEEN 1 AND 7 THEN RAISE EXCEPTION 'name the classes to take off, or all' USING ERRCODE = '22023'; END IF;
  FOREACH x IN ARRAY classes LOOP
    IF x IS NULL OR NOT (x = 'all' OR x = ANY (known)) THEN RAISE EXCEPTION 'not a session class: %', x USING ERRCODE = '22023'; END IF;
  END LOOP;
  IF reason IS NULL OR length(reason) NOT BETWEEN 3 AND 400 THEN RAISE EXCEPTION 'reason: 3 to 400 characters' USING ERRCODE = '22023'; END IF;
  SELECT s.value INTO cur FROM public.core_setting s WHERE s.key = 'write_rules_enforce' FOR UPDATE;   -- held to the end of the transaction
  IF cur IS NULL OR jsonb_typeof(cur) <> 'array' THEN cur := '[]'::jsonb; END IF;
  nxt := CASE WHEN 'all' = ANY (classes) THEN '[]'::jsonb
              ELSE coalesce((SELECT jsonb_agg(a.e ORDER BY a.o) FROM jsonb_array_elements(cur) WITH ORDINALITY a(e, o)
                             WHERE NOT ((a.e #>> '{}') = ANY (classes))), '[]'::jsonb) END;
  IF nxt IS DISTINCT FROM cur THEN
    UPDATE public.core_setting SET value = nxt WHERE key = 'write_rules_enforce';      -- only ever a subset of cur
  END IF;
  g := public.core_operator_group();
  IF g IS NOT NULL THEN
    INSERT INTO public.fact (node, body, source) VALUES (g, jsonb_build_object('kind', 'WriteRulesEnforce', 'op', 'off', 'before', cur,
      'after', nxt, 'reason', reason), 'core:write-rules');
  END IF;
  RETURN jsonb_build_object('before', cur, 'after', nxt);
END$function$;

CREATE OR REPLACE FUNCTION public.core_write_rule_eval(k integer, src uuid, d uuid, adding boolean, rl text, lck boolean)
 RETURNS boolean
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE c text := public.core_class(); me uuid; w record; o text := CASE WHEN adding THEN 'add' ELSE 'end' END; says boolean; h boolean; t boolean; b uuid;
BEGIN
  IF rl IS NULL OR rl NOT IN ('all', 'gate', 'lift') THEN RAISE EXCEPTION 'a write rule''s role is all, gate or lift' USING ERRCODE = '22023'; END IF;
  IF c IS NULL THEN RETURN NULL; END IF;
  BEGIN                                                       -- a rule that fails never fails the write it is put beside
    me := public.core_caller();
    FOR w IN SELECT x.holder, x.dst, x.node_kind FROM (
               SELECT r.holder, r.dst, r.node_kind FROM public.core_write_row r WHERE r.class = c AND r.kind = k AND r.op = o
               UNION ALL                                      -- a package's rows: its landed write.rule declarations, while it holds the kind
               SELECT split_part(dc.key, ':', 5), 'own_record', split_part(dc.key, ':', 6) FROM public.landed_decl dc
                WHERE dc.key LIKE 'write.rule:%' AND split_part(dc.key, ':', 2) = c AND split_part(dc.key, ':', 3) = o
                  AND CASE split_part(dc.key, ':', 4) WHEN 'see' THEN 2 WHEN 'change' THEN 3 WHEN 'in' THEN 5 END = k
                  AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                  AND EXISTS (SELECT 1 FROM public.landed_kind lk WHERE lk.scope = '00000000-0000-0000-0000-000000000001'
                                AND lk.setup = dc.setup AND lk.kname = split_part(dc.key, ':', 6) AND lk.fields IS NOT NULL)) x
             WHERE rl = 'all' OR (rl = 'gate' AND x.holder IN ('any', 'self') AND x.dst = 'any')
                OR (rl = 'lift' AND NOT (x.holder IN ('any', 'self') AND x.dst = 'any')
                    AND NOT (k IN (1, 2, 3) AND x.holder = 'any')) LOOP   -- a lift of a grant or membership names its holder
      CASE w.holder                                           -- no ELSE: a value not known here is an error (20000), never "any"
        WHEN 'any' THEN h := true;
        WHEN 'self' THEN h := coalesce(src = me OR src = public.core_key_id_of(me, 'account-group:' || me::text), false);
        WHEN 'connections' THEN b := public.core_rule_connections(); h := coalesce(b IS NOT NULL AND src = b, false);
      END CASE;
      says := coalesce(says, false);
      CONTINUE WHEN NOT h;                                    -- the target is judged (and locked) only once the holder matched
      CASE w.dst
        WHEN 'any' THEN t := true;
        WHEN 'own_record' THEN
          t := d IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_creator cr WHERE cr.node = d AND cr.holder = me);
          IF t AND lck THEN
            PERFORM 1 FROM public.node n WHERE n.id = d FOR UPDATE;   -- lifted_see's lock, on the caller's own record only: a filing into it now (KEY SHARE) waits
          END IF;
          t := t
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
      says := says OR coalesce(t, false);
    END LOOP;
    RETURN says;                                              -- no rule of the role: NULL
  EXCEPTION WHEN OTHERS THEN                                  -- (a cancelled statement is not caught: it ends as it would without this)
    RAISE NOTICE 'write-rule class=% kind=% op=% role=% error=%', c, k, o, rl, SQLSTATE;
    RETURN CASE WHEN rl = 'all' THEN NULL ELSE false END;     -- the shadow has no opinion; a gate or a lift that fails says no
  END;
END$function$;

CREATE OR REPLACE FUNCTION public.end_due_link()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE r public.link; gone boolean;
BEGIN
  IF TG_OP = 'DELETE' THEN r := OLD; ELSE r := NEW; END IF;
  IF r.kind = 7 THEN                                          -- a kind-7 link went: the node it named is checked again (decision 23)
    INSERT INTO public.core_carry (node) VALUES (r.dst) ON CONFLICT (node) DO NOTHING;
    RETURN NULL;
  END IF;
  gone := EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = r.dst);
  IF TG_OP = 'DELETE' AND gone THEN PERFORM public.core_lost_rec(r.src, r.dst); END IF;   -- the fact the cascade reads as "lost"
  IF TG_OP = 'DELETE' OR gone                                 -- an owner link left, or one was added onto an owner that has ended,
     OR EXISTS (SELECT 1 FROM public.node_end e, public.fact f                     -- or one was added from a node ended for
                 WHERE f.id = e.fact AND e.node = r.src AND f.body->>'reason' = 'owner') THEN        -- reason owner: C10's revive brings it back (Review 36)
    INSERT INTO public.core_carry (node) VALUES (r.src) ON CONFLICT (node) DO NOTHING;
  END IF;
  RETURN NULL;
END$function$;

CREATE OR REPLACE FUNCTION public.fact_end_kept()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
BEGIN
  IF NEW.node = public.core_operator() OR NEW.node = public.core_worker() THEN
    RAISE EXCEPTION 'node % is the operator or the worker and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF public.core_operator() IS NOT NULL AND NEW.node <> public.core_operator() AND public.core_operator() IN (SELECT public.core_operator_walk(NULL))
     AND public.core_operator() NOT IN (SELECT public.core_operator_walk(NEW.node)) THEN   -- a group on the first operator's only path
    RAISE EXCEPTION 'node % holds the first operator''s id in the operator''s group and is not ended', NEW.node USING ERRCODE = '42501';
  END IF;
  IF NEW.node IN (SELECT public.core_operator_walk(NULL))         -- never the last member, nor a group on the last person's path
     AND public.core_operator_remains(NULL) AND NOT public.core_operator_remains(NEW.node) THEN
    RAISE EXCEPTION 'node % is the last member of the operator''s group and is never ended', NEW.node USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$function$;

CREATE OR REPLACE FUNCTION public.link_public()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE adds boolean := TG_OP = 'INSERT' OR (NEW.until IS DISTINCT FROM OLD.until
                                             AND NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until)));
BEGIN
  IF NOT adds THEN RETURN NEW; END IF;          -- ending or shortening a link keeps rule 7 (unpublishing)
  IF NEW.src = '00000000-0000-0000-0000-000000000001' AND NEW.kind IN (2, 3)
     AND NOT (TG_OP = 'INSERT' AND NEW.kind = 3 AND NEW.src = public.core_caller()
              AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = NEW.dst AND kind = 3))   -- a new node's first change link (rule 7's own exemption)
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not make node % readable by everyone (only the operator group publishes)', public.core_caller(), NEW.dst
      USING ERRCODE = '42501';
  END IF;
  IF NEW.kind = 5 AND NEW.dst <> '00000000-0000-0000-0000-000000000001'   -- `in` "all" itself: refused by rule 2 (implicit)
     AND EXISTS (SELECT 1 FROM public.link a
                 WHERE a.dst = ANY (ARRAY[NEW.dst] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = NEW.dst AND c.kind = 5))
                   AND a.kind BETWEEN 2 AND 3 AND a.src = '00000000-0000-0000-0000-000000000001'
                   AND (a.until IS NULL OR a.until > now()))
     AND NOT public.core_public_grantor(public.core_caller()) THEN
    RAISE EXCEPTION 'caller % may not put node % in %, which everyone may see: that makes it readable by everyone (only the operator group publishes)',
      public.core_caller(), NEW.src, NEW.dst USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END$function$;

CREATE OR REPLACE FUNCTION public.link_rights()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE r public.link; me uuid := public.core_caller(); adding boolean; ok boolean; c bigint; passed boolean := false; b timestamptz; opg boolean := false; g uuid; says boolean; enf boolean;
BEGIN
  -- step 17: the core's own sweep (core_sweep, called from a trigger, or the owner's repair under its mark) removes links whose writer
  -- lost the route; no caller check applies
  IF current_setting('core.sweep', true) = '1' AND (pg_trigger_depth() > 1 OR EXISTS (SELECT 1 FROM public.core_sweeping p WHERE p.xid = pg_current_xact_id())) THEN RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END; END IF;
  IF TG_OP = 'INSERT' THEN r := NEW; adding := true;
  ELSIF TG_OP = 'DELETE' THEN r := OLD; adding := false;
  ELSE
    IF NEW.until IS NOT DISTINCT FROM OLD.until THEN RETURN NEW; END IF;
    r := OLD; adding := NOT (NEW.until IS NOT NULL AND (OLD.until IS NULL OR NEW.until < OLD.until));   -- later or no end = like adding
  END IF;
  IF r.kind IN (1, 5) THEN
    IF r.kind = 1 THEN g := public.core_operator_group(); END IF;   -- once per link, and only for a member link
    IF r.kind = 1 AND g IS NOT NULL AND (r.dst = g OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.dst AND c.kind = 1 AND c.anc = g)) THEN
      -- the operator's group is its members': a member adds (with the person's consent or a signed pass, below) and removes
      -- any member, a member leaves; change on the group node is not membership. Its first member only is added by the group's
      -- creator (bootstrap.sql, the seeds), while it has none.
      -- The same holds for every group inside it, at any depth: change on a group inside is not membership either.
      opg := public.core_is_operator(me)
             OR (adding AND r.dst = g AND public.core_may_change(r.dst)
                 AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 1));
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg ELSE r.src = me OR opg END;
      -- a group brought inside carries no person in who is not already a member or the caller: nobody becomes an operator through
      -- a group without their own consent (a person is added alone, with consent or a signed pass, below)
      IF ok AND adding AND EXISTS (SELECT 1 FROM public.closure c JOIN public.core_identity i ON i.id = c.node
                                    WHERE c.anc = r.src AND c.kind = 1 AND c.node <> me AND NOT public.core_operator_member(c.node)) THEN
        ok := false;
      END IF;
    ELSE
      opg := public.core_may_change(r.dst);
      ok := CASE WHEN adding THEN public.core_may_change(r.src) AND opg
                 ELSE r.src = me OR public.core_may_change(r.src) OR opg END;
    END IF;
    -- step 14: a member link may also be added by a holder of change on the group, when the person (the link's source) wrote a
    -- live, unused consent for exactly this group on its own node; the insert uses the consent up. No grant on the person.
    IF (NOT ok OR (r.src <> me AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)))
       AND TG_OP = 'INSERT' AND r.kind = 1 AND opg THEN
      PERFORM 1 FROM public.node n WHERE n.id = r.src FOR NO KEY UPDATE;      -- one consent at a time (concurrent inserts wait)
      SELECT f.id INTO c FROM public.fact f
       WHERE f.node = r.src AND f.source = 'consent' AND f.by = r.src
         AND f.body->>'consent' = 'member' AND f.body->>'group' = r.dst::text
         AND CASE WHEN pg_input_is_valid(f.body->>'until', 'timestamptz') THEN (f.body->>'until')::timestamptz > clock_timestamp()
                       AND (f.body->>'until')::timestamptz <= f.at + interval '7 days' ELSE false END
         AND NOT EXISTS (SELECT 1 FROM public.fact u WHERE u.node = r.src AND u.source = 'consent-used' AND u.body->>'consent_used' = f.id::text)
       ORDER BY f.id LIMIT 1;
      IF c IS NOT NULL THEN
        INSERT INTO public.fact (node, body, source) VALUES (r.src, jsonb_build_object('consent_used', c::text, 'group', r.dst), 'consent-used');
        ok := true; passed := true;
      END IF;
    END IF;
  ELSIF r.kind IN (2, 3) THEN
    IF TG_OP = 'INSERT' AND r.kind = 3 AND r.src = me AND NOT EXISTS (SELECT 1 FROM public.link WHERE dst = r.dst AND kind = 3) THEN
      ok := true;                                    -- a new node's first change link (written by node_owner)
    ELSIF adding THEN
      ok := public.core_may_change(r.dst);
    ELSE
      -- S6 as narrowed: a grant WRITTEN BY the node's creator is ended only by the creator or its holder; any other
      -- grant by any holder of change (the creator's own change: R6 below). Open question: is change one right or three (edit, grant,
      -- land)? This is the line to edit if the answer differs.
      ok := r.src = me OR CASE WHEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r."by")
                               THEN EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = me)
                               ELSE public.core_may_change(r.dst) END;
    END IF;
  ELSIF r.kind = 110 AND r.src = '00000000-0000-0000-0000-000000000001' THEN
    ok := public.core_is_operator(me);                 -- a landing on "all" is a member's, not its creator's change on "all"
  ELSE
    ok := public.core_may_change(r.src)
          OR (r.kind = 7 AND NOT adding AND public.core_may_change(r.dst));   -- kind 7: its target's changer may end it too (C9)
  END IF;
  -- step 15 (R6 owners, R5 containers): checked after the rights above, for every caller
  IF ok AND r.kind = 3 AND NOT adding AND r.src <> me THEN
    IF r.src = r.dst AND EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) THEN ok := false;   -- a person's own change: only theirs to end
    ELSIF EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.dst AND k.holder = r.src) THEN ok := false;   -- the creator's: only the creator's
    END IF;
  END IF;
  IF ok AND r.kind = 3 AND adding AND TG_OP = 'INSERT' AND r.src = r.dst AND NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.dst AND l.kind = 3) THEN
    ok := false;                                       -- N -change-> N on a non-identity node: a holder nobody can act as (F11)
  END IF;
  IF ok AND r.kind = 1 AND adding THEN
    IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src) AND r.src <> me AND NOT passed
       AND NOT EXISTS (SELECT 1 FROM public.core_pass p WHERE p.xid = pg_current_xact_id() AND p.person = r.src) THEN ok := false;   -- a person as a member: theirs, consent or a signed pass
    ELSIF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.dst) AND r.dst <> me THEN ok := false;   -- a person used as a group: theirs only
    ELSIF EXISTS (SELECT 1 FROM public.link l WHERE l.src = r.dst AND l.kind = 5) THEN ok := false;   -- a group filed in a collection (R5)
    END IF;
  END IF;
  -- step 16 (R9): landing a setup needs the scope's creator (or, on "all", a member of the operator's group), and a sane number in its body
  IF ok AND r.kind = 110 AND adding THEN
    IF NOT (CASE WHEN r.src = '00000000-0000-0000-0000-000000000001' THEN public.core_is_operator(me)   -- only a member, on "all"
                 ELSE EXISTS (SELECT 1 FROM public.core_creator k WHERE k.node = r.src AND k.holder = me) END) THEN ok := false;
    ELSIF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = r.dst AND pg_input_is_valid(n.body, 'jsonb')
                        AND jsonb_typeof(n.body::jsonb->'version') = 'number' AND (n.body::jsonb->>'version')::numeric BETWEEN 1 AND 1000000) THEN
      RAISE EXCEPTION 'a setup is landed only when its body carries a number from 1 to 1,000,000' USING ERRCODE = '42501';
    END IF;
  END IF;
  IF ok AND r.kind = 5 AND adding AND (EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = r.src)
                                       OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = r.src AND l.kind = 1)) THEN
    ok := false;                                       -- a person or a group is never filed in a collection (R5)
  END IF;
  -- ---- step 23 (33-bounded.sql): a bounded caller (B1, B3)
  b := public.core_bounded_until();
  IF ok AND b IS NOT NULL AND r.kind IN (1, 2, 3, 5) THEN
    IF NOT adding THEN
      ok := r.src = me;                                -- B1: gives up its own grant or leaves; removes nobody else's link
    ELSIF TG_OP = 'INSERT' AND r.kind = 3 AND pg_trigger_depth() > 1 AND r.src = me AND r.dst = me AND r.until IS NULL
          AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.dst = me AND l.kind IN (2, 3)) THEN
      ok := true;                                      -- its own person node's first change link (core_node_self, node_owner)
    ELSE
      ok := false;                                     -- B1: no grant, membership or filing, and no longer grant
    END IF;
  END IF;
  -- ---- write rules: a shadow, or, for a class the operator lists in write_rules_enforce (write-rules-enforce), the answer. Only for a
  -- link a statement wrote (depth 1): the links the core's own triggers write are not a session's. An ok that is not known lets the link
  -- through below, so it counts as allowed. Every time a gate answers, or the class is enforced, core_write_decision counts it by
  -- (class, kind, op, gate's answer, the core's answer): the agreement the flip waits on, both directions apart. Only gate
  -- rows are read here (rules-lifts, 83-write-rule-roles.sql): a lift row is an exception to brain-api's open fence, never a narrowing.
  -- When the class is enforced, a gate that names (class, kind, op) narrows the core's answer (an error in it refuses: E2);
  -- no gate for it leaves the core's answer, as before enforcing. No id is kept or said.
  IF pg_trigger_depth() = 1 THEN
    says := public.core_write_rule_gate(r.kind, r.src, r.dst, adding);
    enf := public.core_write_enforced(public.core_class());
    IF says IS NOT NULL OR enf THEN
      INSERT INTO public.core_write_decision AS w (class, kind, op, rules, core) VALUES (coalesce(public.core_class(), 'none'), r.kind,
        CASE WHEN adding THEN 'add' ELSE 'end' END, CASE WHEN says THEN 'allow' WHEN NOT says THEN 'refuse' ELSE 'none' END,
        CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END)
        ON CONFLICT (class, kind, op, rules, core) DO UPDATE SET n = w.n + 1, last_at = now();
    END IF;
    IF says IS NOT NULL AND says <> coalesce(ok, true) THEN
      RAISE NOTICE 'write-rule class=% kind=% op=% rules=% core=%', public.core_class(), r.kind, CASE WHEN adding THEN 'add' ELSE 'end' END,
        CASE WHEN says THEN 'allow' ELSE 'refuse' END, CASE WHEN coalesce(ok, true) THEN 'allow' ELSE 'refuse' END;
    END IF;
    IF enf AND says IS NOT NULL THEN ok := coalesce(ok, true) AND says; END IF;   -- a gate only narrows: the core's refusal stands
  END IF;
  -- ---- end of the write-rule shadow
  IF NOT ok THEN
    RAISE EXCEPTION 'caller % may not % this link (% -%-> %)', me, CASE WHEN adding THEN 'add' ELSE 'end' END, r.src, r.kind, r.dst USING ERRCODE = '42501';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END$function$;

UPDATE public.core_write_rule_yes SET words = 'reproduces the earlier own_see lift (server.py lifted_see), no widening'
 WHERE key IN ('write.rule:connector:add:see:connections:KeyConnection', 'write.rule:connector:add:see:connections:OAuthConnection', 'write.rule:open:add:see:connections:KeyConnection', 'write.rule:open:add:see:connections:OAuthConnection')
   AND encode(sha256(convert_to(words, 'UTF8')), 'hex') = '6452dcf0dd63b832bc97d079a9b03a670b8b000e2c863d163d665cca94de4f76';

RESET ROLE;

-- owned by another role: replaced by the migrating role, as in the earlier steps
CREATE OR REPLACE FUNCTION public.core_lapse_rec(s uuid, d uuid, k smallint, u timestamp with time zone)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'pg_temp'
AS $function$
DECLARE b jsonb := jsonb_build_object('op', 'link.until', 'lid', nextval('public.link_rec_seq'), 'kind', k, 'until', u, 'lapsed', true);
BEGIN   -- the same two half-facts link_rec writes (07-record.sql:40-42), same end time: replay is unchanged
  IF s <> '00000000-0000-0000-0000-000000000001'::uuid THEN     -- "all" is no reader to tell: no src half on its node
    INSERT INTO public.fact (node, body, source) VALUES (s, b || '{"side": "src"}', 'core');
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (d, b || '{"side": "dst"}', 'core');
END$function$;
