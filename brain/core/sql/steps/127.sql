-- What         an install counts misfits once, and a version that was written but never came into force comes into force; a declared right
--              is given once and only on what a declaration made; the end of a permission alone looks for sight; the lists of tools, a whole
--              count and a list by kind beside waiting records read less; two more numbers in the health report;
--              a kind may leave its other links free
-- Rows         none is written, changed or deleted by the step
-- Access       NARROWER: a declared right that was ended is not given again, and a record that a person made at a declared key gets none and
--              is filed nowhere; a collection in a folder that two packages share is taken by neither; no package keeps a person's
--              permission, connection or credential when they delete themselves. Nobody gains a right. The step ends nobody's sight:
--              core_sight_left names what still stands, and only who runs the brain calls its repair
-- Way back     a new step with the functions as step 126 had them, and those made here dropped; nothing written meanwhile depends on them,
--              but for a kind that leaves its other links free: its list is closed again
-- from_sql: bb40d21c6dd45d9a
-- compat_min: 56
SET ROLE core_owner;

-- Whether a declaration made the person's node n. Sign-in writes such a node and what its entry names in one transaction, as the person: so
-- the change record of the transaction that made n holds a right on it for a group that an operator made, or its filing in a collection that
-- an operator made. A node the person made at the same key has neither.
CREATE FUNCTION core_account_made(person uuid, n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM (SELECT f.tx, f.by FROM public.fact f WHERE f.node = n ORDER BY f.id LIMIT 1) m      -- n's first fact is of its making
     JOIN public.fact h ON h.tx = m.tx AND h.node = n AND h.by = person AND h.source = 'core' AND h.body->>'op' = 'link.add'
          AND ((h.body->>'side' = 'dst' AND h.body->>'kind' IN ('2', '3')) OR (h.body->>'side' = 'src' AND h.body->>'kind' = '5'))
     JOIN public.fact o ON o.tx = m.tx AND o.node <> n AND o.source = 'core' AND o.body->>'op' = 'link.add' AND o.body->>'lid' = h.body->>'lid'
     JOIN public.core_creator c ON c.node = o.node
    WHERE m.by = person AND c.holder <> person AND public.core_operator_member(c.holder)) $$;

-- Whether holder once had a right of kind k on n that was taken away, as the change record tells it: the two halves of an end carry one number.
CREATE FUNCTION core_right_ended(p_holder uuid, n uuid, k smallint) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact d JOIN public.fact u ON u.tx = d.tx AND u.node = p_holder AND u.source = 'core'
                         AND u.body->>'lid' = d.body->>'lid' AND u.body->>'side' = 'src'
                  WHERE d.node = n AND d.body->>'kind' = k::text AND d.source = 'core' AND d.body->>'op' = 'link.remove' AND d.body->>'side' = 'dst') $$;

-- For one person, as that person: each declared right that is missing on a node a declaration made for them is added. A right that was there and
-- was ended is not given again, whoever gave it and whoever ended it, and a node the person made at a declared key is left as it is. One this
-- function gave that the entry no longer declares stays, and is counted in a notice. A right somebody gave by hand stays, declared or not. A
-- right names its group by the operator's key or by id. -> how many rights were added
CREATE OR REPLACE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; s bigint; declared text[]; whole boolean; changed integer := 0; kept integer := 0;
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
    CONTINUE WHEN NOT EXISTS (SELECT 1 FROM public.node WHERE id = n) OR NOT public.core_account_made(person, n);
    declared := '{}'; whole := true;
    FOR r IN SELECT x FROM jsonb_array_elements(e->'rights') x LOOP
      k := CASE r->>'kind' WHEN 'see' THEN 2 WHEN 'change' THEN 3 END;
      IF k IS NULL OR jsonb_typeof(r->'group') IS DISTINCT FROM 'string' THEN whole := false; CONTINUE; END IF;
      IF r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$' THEN
        holder := (r->>'group')::uuid;                            -- the Group's id, as a landed declaration names it
      ELSE
        PERFORM set_config('core.caller', op::text, true);
        holder := public.core_key_id(r->>'group');                -- in an older brain: the operator's node at that key
        PERFORM set_config('core.caller', person::text, true);
      END IF;
      declared := declared || (holder || ' ' || k);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      CONTINUE WHEN public.core_right_ended(holder, n, k);
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k) RETURNING seq INTO s;   -- as the Person: the rules judge it as at sign-in
        INSERT INTO public.core_declared_right VALUES (n, holder, k, s)
          ON CONFLICT ON CONSTRAINT core_declared_right_pkey DO UPDATE SET link = excluded.link;
        changed := changed + 1;
      EXCEPTION WHEN OTHERS THEN NULL;                             -- refused (the rules, a Group not seeded): left as it is
      END;
    END LOOP;
    CONTINUE WHEN NOT whole;                                       -- an entry that cannot be read in full is not counted
    kept := kept + (SELECT count(*) FROM public.core_declared_right d WHERE d.node = n AND d.holder || ' ' || d.kind <> ALL (declared));
  END LOOP;                                                        -- a right the entry no longer declares is counted and stays
  IF kept > 0 THEN RAISE NOTICE 'declared rights kept that the declaration no longer names: %', kept; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN changed;
END$$;

-- A new account's node is filed in a collection its declaration names, which the person may not change. It is allowed only for a node a
-- declaration made, or that this same write makes (its filing is then the first that says so), and when the filing gives nobody a right they
-- did not already get from the same declaration.
CREATE OR REPLACE FUNCTION core_account_in_why(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; tb jsonb; see uuid[]; chg uuid[]; ts uuid[]; was text := current_setting('core.caller', true); g uuid; n uuid; me uuid := public.core_caller();
BEGIN
  IF k IS NULL OR k !~ '^[a-z][a-z0-9_-]{0,63}$' OR target IS NULL THEN RETURN 'not declared'; END IF;
  SELECT x.value INTO d FROM public.core_declarations() x WHERE x.key = 'account.new:' || k;
  IF d IS NULL OR jsonb_typeof(d->'in') IS DISTINCT FROM 'array' OR jsonb_array_length(d->'in') > 4
     OR NOT (d->'in') @> to_jsonb(ARRAY[target::text]) THEN RETURN 'not declared'; END IF;
  -- the entry's rights groups: its own rights, then each account.right:<key>:<group> another setup declared (connections.new_account)
  SELECT coalesce(array_agg((r->>'group')::uuid) FILTER (WHERE r->>'kind' IN ('see', 'change')), '{}'),
         coalesce(array_agg((r->>'group')::uuid) FILTER (WHERE r->>'kind' = 'change'), '{}')
    INTO see, chg
    FROM (SELECT r FROM jsonb_array_elements(CASE WHEN jsonb_typeof(d->'rights') = 'array' THEN d->'rights' ELSE '[]' END) r
           WHERE jsonb_typeof(r) = 'object' AND r->>'group' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
          UNION ALL
          SELECT jsonb_build_object('group', split_part(x.key, ':', 3), 'kind', x.value->>'kind') FROM public.core_declarations() x
           WHERE x.key LIKE 'account.right:' || k || ':%' AND split_part(x.key, ':', 3) ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') q;
  SELECT public.b2_json(t.body) INTO tb FROM public.node t WHERE t.id = target;
  IF tb IS NULL OR tb->>'kind' IS DISTINCT FROM 'Collection' THEN RETURN 'not a collection'; END IF;
  IF EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = target) THEN RETURN 'ended'; END IF;
  IF EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = target) OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = target AND l.kind = 1) THEN
    RETURN 'not a collection';
  END IF;
  ts := ARRAY[target] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = target AND c.kind = 5);
  IF EXISTS (SELECT 1 FROM public.link l WHERE l.dst = ANY (ts) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now())
              AND NOT (l.src = ANY (CASE WHEN l.kind = 3 THEN chg ELSE see END))) THEN
    RETURN 'a holder outside the declared rights';
  END IF;
  IF person IS NULL THEN RETURN NULL; END IF;
  IF me IS DISTINCT FROM person AND NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'only the Person, or the operator for a Person, reads why' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = person) OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = person) THEN
    RETURN 'not a person';
  END IF;
  g := public.core_key_id_of(person, 'account-group:' || person::text);
  n := public.core_space_key_id(g, k);
  IF NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = n) THEN RETURN 'no node'; END IF;
  IF NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder = person)
     OR EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = n)
     OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = 1)
     OR NOT (public.core_account_made(person, n) OR public.core_made_here(n)) THEN RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', person::text, true);
  IF NOT public.core_may_change(n) THEN PERFORM set_config('core.caller', coalesce(was, ''), true); RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN NULL;
END$$;

-- Whether n is a permission: its kind says so, now or in an earlier revision, or a permission's own fact stands on it. A record that is none
-- is ended without a read of the marks.
CREATE FUNCTION core_is_permission(n uuid) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN coalesce(public.core_kind_of(n) = 'Grant', false)
      OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.body->>'kind' = 'grant')
      OR EXISTS (SELECT 1 FROM public.fact f WHERE f.node = n AND f.source = 'core' AND f.body->>'op' = 'node.edit'
                    AND public.b2_json(f.body->>'prev')->>'kind' = 'Grant');
END$$;

CREATE OR REPLACE FUNCTION permission_over() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_is_permission(NEW.node) THEN PERFORM public.core_sight_end(NEW.node); END IF;
  RETURN NULL;
END$$;

-- Permissions that are over while sight given through them still stands: a brain has them from before their end took the sight with it. It
-- starts from the marks, so it finds those of a connection that no package declares any more, and takes only what core_sight_end would end.
CREATE FUNCTION core_sight_left() RETURNS TABLE (permission uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT p.id FROM (SELECT DISTINCT f.node, f.body->>'group' AS grp, f.by AS writer FROM public.fact f
                              WHERE f.body->>'kind' = 'grant-sight' AND f.source = 'grant-sight') m
   CROSS JOIN LATERAL (SELECT x.body FROM public.fact x WHERE x.node = m.node AND x.body->>'kind' = 'grant-sight' AND x.source = 'grant-sight'
                          AND x.body->>'group' = m.grp AND x.by = m.writer ORDER BY x.at DESC, x.id DESC LIMIT 1) t       -- the writer's newest mark
   CROSS JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(t.body->>'grant', 'uuid') THEN (t.body->>'grant')::uuid END AS id,
                              CASE WHEN pg_input_is_valid(m.grp, 'uuid') THEN m.grp::uuid END AS grp) p
   WHERE NOT t.body ? 'dropped'
     AND EXISTS (SELECT 1 FROM public.link l WHERE l.src = p.grp AND l.dst = m.node AND l.kind = 2 AND l.by = m.writer)
     AND (EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = p.id)
          OR EXISTS (SELECT 1 FROM public.fact r WHERE r.node = p.id AND r.body->>'kind' = 'grant' AND r.body->>'state' IN ('revoked', 'expired')))
     AND public.core_is_permission(p.id) $$;

-- Ends that sight. -> how many links it ended. Nothing calls it: it takes sight away from people who have it, so whoever runs this brain
-- decides, after the count.
CREATE FUNCTION core_sight_left_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE p uuid; t bigint := 0; me text := current_setting('core.caller', true);
BEGIN
  INSERT INTO public.core_sweeping VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  PERFORM set_config('core.caller', coalesce(nullif(me, ''), public.core_operator()::text), true);
  FOR p IN SELECT s.permission FROM public.core_sight_left() s LOOP t := t + public.core_sight_end(p); END LOOP;
  PERFORM set_config('core.caller', coalesce(me, ''), true);
  DELETE FROM public.core_sweeping WHERE xid = pg_current_xact_id();
  RETURN t;
END$$;

-- A node is the caller's alone when only the caller and machines may change it, and only they and the operator itself see it or are
-- members of it. Of those, these go:
--   A  each one the caller may change for good, in no collection
--   B  each one the caller may see and some machine may change, in no collection: what an automation keeps for the caller
--   C  then, until nothing is added, each one filed only in collections already taken
--   D  what the core keeps about the caller: their sign-in's record and their budget; and each record of a kind declared erase.person:<Kind>
--      whose named field holds the caller's id, when no other person sees or changes it. The setup that declares it declares the kind too
-- Any other node somebody else may change, see or is a member of stays, and so does what is filed in a shared collection. So does a node of a
-- kind declared erase.keep:<Kind>, with no link to the caller, but for kinds the core itself writes: a permission, a connection and a credential
-- of theirs are never kept. A right that ran out counts for nobody. A group only the caller is in and may change
-- stands for the caller here.
CREATE OR REPLACE FUNCTION core_erase_set(me uuid) RETURNS uuid[] LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t uuid[]; self uuid[]; op uuid := public.core_operator(); near uuid[]; mach uuid[]; more uuid[]; rounds int := 0;
BEGIN
  -- a group only the caller is in and only the caller may change stands for the caller
  self := me || ARRAY(SELECT DISTINCT g.dst FROM public.link g WHERE g.src = me AND g.kind IN (1, 3) AND g.dst <> me
     AND EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node = me)
     AND NOT EXISTS (SELECT 1 FROM public.closure m WHERE m.anc = g.dst AND m.kind = 1 AND m.node NOT IN (me, g.dst))
     AND NOT EXISTS (SELECT 1 FROM public.link c WHERE c.dst = g.dst AND c.kind = 3 AND c.src NOT IN (me, g.dst) AND (c.until IS NULL OR c.until > now())));
  -- the nodes the caller has a live change or see on, and the machines among every other node with a link to them
  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO near FROM public.link l
   WHERE l.src = ANY (self) AND l.kind IN (2, 3) AND (l.until IS NULL OR l.until > now()) AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid AND l.dst <> op;
  SELECT public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
   WHERE o.dst = ANY (near) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self);

  SELECT coalesce(array_agg(DISTINCT n), '{}') INTO t FROM unnest(near) n
   WHERE n <> ALL (mach)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = n AND c.kind = 5)
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                      AND o.src <> ALL (self || mach))
     AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = n AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                      AND s.src <> op AND s.src <> ALL (self || mach))
     AND (EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3 AND l.until IS NULL)        -- A
          OR (EXISTS (SELECT 1 FROM public.link o WHERE o.dst = n AND o.kind = 3)                                     -- B
              AND NOT EXISTS (SELECT 1 FROM public.link l WHERE l.src = ANY (self) AND l.dst = n AND l.kind = 3
                                                                            AND (l.until IS NULL OR l.until > now()))));
  LOOP                                                                                                                    -- C
    SELECT coalesce(array_agg(DISTINCT f.src), '{}') INTO more FROM public.link f
     WHERE f.kind = 5 AND f.dst = ANY (t) AND f.src <> ALL (t) AND f.src <> me AND f.src <> op
       AND f.src <> '00000000-0000-0000-0000-000000000001'::uuid;
    IF cardinality(more) > 0 THEN
      SELECT mach || public.core_erase_machines(coalesce(array_agg(DISTINCT o.src), '{}')) INTO mach FROM public.link o
       WHERE o.dst = ANY (more) AND o.kind IN (1, 2, 3) AND o.src <> ALL (self) AND o.src <> ALL (mach);
      SELECT coalesce(array_agg(m), '{}') INTO more FROM unnest(more) m
       WHERE m <> ALL (mach)
         AND NOT EXISTS (SELECT 1 FROM public.link x WHERE x.src = m AND x.kind = 5 AND x.dst <> ALL (t))
         AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = m AND o.kind = 3 AND (o.until IS NULL OR o.until > now())
                          AND o.src <> ALL (self || mach))
         AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.dst = m AND s.kind IN (1, 2) AND (s.until IS NULL OR s.until > now())
                          AND s.src <> op AND s.src <> ALL (self || mach));
    END IF;
    EXIT WHEN cardinality(more) = 0;
    rounds := rounds + 1;
    IF rounds > 64 THEN RAISE EXCEPTION 'erase: collections nest deeper than 64' USING ERRCODE = '54000'; END IF;
    t := t || more;
  END LOOP;
  t := ARRAY(SELECT x FROM unnest(t) x
             UNION
             SELECT n.id FROM public.node n                                                                               -- D
              WHERE n.id = ANY (CASE WHEN op IS NULL THEN '{}' ELSE ARRAY[public.core_key_id_of(op, 'identity:' || me), public.core_key_id_of(op, 'node-budget:' || me)] END)
             UNION
             SELECT h.node FROM public.landed_decl dc
               JOIN public.landed_kind lk ON lk.setup = dc.setup AND lk.scope = '00000000-0000-0000-0000-000000000001'
                                         AND lk.kname = substr(dc.key, length('erase.person:') + 1)
               JOIN public.record_head h ON h.kind = lk.kname
               JOIN public.node n ON n.id = h.node
              WHERE dc.key LIKE 'erase.person:%' AND public.b2_json(n.body) ->> (dc.value #>> '{}') = me::text AND n.id <> me AND n.id <> op
                AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)
                AND NOT EXISTS (SELECT 1 FROM public.link s WHERE s.kind IN (1, 2, 3) AND (s.until IS NULL OR s.until > now()) AND s.src <> op AND s.src <> ALL (self)
                                   AND s.dst = ANY (ARRAY(SELECT n.id UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = n.id AND c.kind = 5))
                                   AND s.src <> ALL (public.core_erase_machines(ARRAY[s.src]))));
  -- kept: a node whose kind is declared erase.keep:<Kind> by a setup on "all" that is not ended and that declares the kind itself
  -- (landed_kind, read as a landing reads its own declarations) stays; the delete below still removes every link to
  -- or from the caller, so no link of the caller's is left on it. A declaration on another setup's kind keeps nothing,
  -- nor does one on a permission, a connection or a credential: those are the core's kinds, and a person's end with them.
  RETURN ARRAY(SELECT n FROM unnest(t) n
               LEFT JOIN LATERAL (SELECT CASE WHEN pg_input_is_valid(x.body, 'jsonb') THEN x.body::jsonb ->> 'kind' END AS kind
                                    FROM public.node x WHERE x.id = n) k ON true
              WHERE k.kind IS NULL OR k.kind IN ('Grant', 'Connection', 'Credential') OR NOT EXISTS (
                      SELECT 1 FROM public.landed_decl dc JOIN public.landed_kind lk ON lk.setup = dc.setup
                       WHERE dc.key = 'erase.keep:' || k.kind AND dc.value = 'true'::jsonb
                         AND lk.scope = '00000000-0000-0000-0000-000000000001' AND lk.kname = k.kind
                         AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = dc.setup)));
END$$;

-- What is wrong with a Kind/2 itself, read at landing; NULL when nothing.
CREATE OR REPLACE FUNCTION b2_kind_bad(b jsonb) RETURNS text LANGUAGE sql IMMUTABLE AS $$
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

-- A declared link (code 100 or more, but 110): the source's Kind/2 lists the code, and the target's kind is one it names. A Kind/2 whose
-- other_links are free leaves alone the codes it does not list.
CREATE OR REPLACE FUNCTION b2_link(s uuid, d uuid, code int) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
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
    CONTINUE WHEN l IS NULL AND r.spec->>'other_links' = 'free';
    CONTINUE WHEN l IS NOT NULL AND (NOT l ? 'to' OR coalesce(l->'to' @> to_jsonb(dk), false));
    IF r.mode = 'refuse' THEN
      RAISE EXCEPTION 'kind %: link % to a % is not declared for it in a scope this node is in', k, code, coalesce(dk, 'node')
        USING ERRCODE = '23514';
    END IF;
    PERFORM public.b2_warn(s, r.setup, k, ARRAY['link:' || code || '>' || coalesce(dk, '-')]);
  END LOOP;
END$$;

-- How many rights that a declaration gave on a new account's records still stand though no declaration in force names them any more: the setup
-- was ended, or a newer version leaves the right out or gives another kind. They stay by design (core_account_rights); this only counts them.
-- A right that was ended, or was given again by hand, is not counted. It reads core_declared_right once, and for each row the link by its key,
-- the record's maker by its key, and the few account declarations; no history.
CREATE FUNCTION core_declared_left_count() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH named AS MATERIALIZED (
      SELECT split_part(x.key, ':', 2) AS k, r->>'group' AS holder, r->>'kind' AS kind FROM public.core_declarations() x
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

-- Whether apply may take x, a record written before apply existed, into manager mgr as kind k, and why: {by: package}, or
-- {by: setup, setup: <id>}, or {by: automation, automation: <id>}, or {by: key, setup: <id>}, or NULL for no. Every one of these must hold:
--   · its body's kind is k
--   · the caller may see it
--   · the operator wrote it and every one of its revisions (core_apply_op_written)
--   · it is no record of the core's own access kinds, and no Setup
--   · it is landed nowhere itself, and filed, at any depth, in nothing landed on any scope
--   · its package is mgr. When its body has a package field, that field says so and nothing else counts ({by: package}). When it has none,
--     its filing says so: a live `in` from x to a Setup named mgr that the operator alone wrote, added by the operator under no automation's
--     cause and never removed in x's record; and no `in` from x, live or removed, to a Setup or a landable Collection of another name, nor
--     to one the record cannot name ({by: setup})
--   · an Identity only as an automation identity, by its place and its use: it sits at the operator's key
--     automation-identity:<its automation field>, its package field (if any) names mgr, and an Automation that the operator filed in
--     mgr's landed Setup on "all" runs as it ({by: automation}). One written before apply was never filed in its Setup, so the filing
--     rule above cannot find it
--   · a Collection filed in no Setup, by its own key ({by: key}): it sits at the operator's key collection:<folder>/<name>, and mgr's landed
--     Setup on "all", live and the operator's alone, sits at the operator's key setup:<folder>/<version> and has no `owns`: one that lists its
--     records says itself what is its own. When another package has a live Setup in force in that folder too, the key names neither, and
--     neither takes it. Never a Group: who is in one gets what it is given, and its records go with it
-- Otherwise the key counts for nothing. Taking a record in gives nobody a right to it. core_apply_diff has already checked that x is in no
-- landed Setup and at one of the manager's desired keys.
CREATE OR REPLACE FUNCTION core_apply_adoptable(x uuid, mgr text, k text) RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE b jsonb; s uuid;
BEGIN
  IF x IS NULL OR mgr IS NULL OR k IS NULL
     OR k IN ('Setup', 'Person', 'PersonIdentity', 'Credential', 'Invites', 'SigninPairs', 'Group', 'Grant', 'Connection') THEN
    RETURN NULL;
  END IF;
  SELECT public.b2_json(n.body) INTO b FROM public.node n WHERE n.id = x;
  IF NOT FOUND OR b->>'kind' IS DISTINCT FROM k OR NOT public.core_may_see(x) OR NOT public.core_apply_op_written(x)
     OR EXISTS (SELECT 1 FROM public.landed ld WHERE ld.setup = x)
     OR EXISTS (SELECT 1 FROM public.landed ld                   -- filed in a Setup (or Collection) landed on any scope,
                 WHERE ld.setup IN (SELECT l.dst FROM public.link l WHERE l.src = x AND l.kind = 5   -- directly or through
                                    UNION SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5)) THEN   -- collections
    RETURN NULL;
  END IF;
  IF k = 'Identity' THEN                                         -- an automation identity, by its place and its use
    IF jsonb_typeof(b->'automation') IS DISTINCT FROM 'string' OR (b ? 'package' AND b->>'package' IS DISTINCT FROM mgr)
       OR NOT pg_input_is_valid(b->>'automation', 'uuid')
       OR public.core_key_id_of(public.core_operator(), 'automation-identity:' || (b->>'automation')) IS DISTINCT FROM x THEN
      RETURN NULL;
    END IF;
    SELECT a.id INTO s FROM public.landed ld JOIN public.link l ON l.dst = ld.setup AND l.kind = 5 AND l.by = public.core_operator()
      JOIN public.node a ON a.id = l.src
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr
       AND public.b2_json(a.body)->>'kind' = 'Automation' AND public.b2_json(a.body)->>'run_as' = x::text
       AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node IN (a.id, ld.setup))      -- one that runs: an ended automation vouches for nothing
       AND public.core_apply_op_written(a.id) AND public.core_apply_op_written(ld.setup)
       AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(a.id) e WHERE e.dst = ld.setup
                        AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
     ORDER BY a.id LIMIT 1;
    RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'automation', 'automation', s) END;
  END IF;
  IF b ? 'package' THEN
    RETURN CASE WHEN b->>'package' = mgr THEN jsonb_build_object('by', 'package') END;
  END IF;
  IF EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e LEFT JOIN public.node d ON d.id = e.dst
                     LEFT JOIN LATERAL (SELECT public.b2_json(d.body) AS j) db ON true
              WHERE d.id IS NULL OR (db.j->>'kind' = 'Setup' AND db.j->>'name' IS DISTINCT FROM mgr)
                 OR (db.j->>'kind' = 'Collection' AND db.j->>'name' IS NOT NULL AND jsonb_typeof(db.j->'version') = 'number'
                     AND db.j->>'name' IS DISTINCT FROM mgr)) THEN   -- a landable Collection of another name, as a Setup
    RETURN NULL;
  END IF;
  SELECT l.dst INTO s FROM public.link l JOIN public.node d ON d.id = l.dst
   WHERE l.src = x AND l.kind = 5 AND l.by = public.core_operator()
     AND public.b2_json(d.body)->>'kind' = 'Setup' AND public.b2_json(d.body)->>'name' = mgr
     AND public.core_apply_op_written(d.id)
     AND NOT EXISTS (SELECT 1 FROM public.core_apply_in_events(x) e WHERE e.dst = d.id
                      AND (e.op = 'link.remove' OR e.writer IS DISTINCT FROM public.core_operator() OR e.caused))
   ORDER BY l.dst LIMIT 1;
  IF s IS NOT NULL THEN RETURN jsonb_build_object('by', 'setup', 'setup', s); END IF;
  IF k = 'Collection' THEN
    SELECT ld.setup INTO s FROM public.landed ld JOIN public.node m ON m.id = ld.setup
     WHERE ld.scope = '00000000-0000-0000-0000-000000000001' AND ld.name = mgr AND NOT public.b2_json(m.body) ? 'owns'
       AND public.core_apply_op_written(ld.setup) AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = ld.setup)
       AND public.core_apply_folder(ld.setup, 'setup') = public.core_apply_folder(x, 'collection')
       AND NOT EXISTS (SELECT 1 FROM public.landed o WHERE o.scope = ld.scope AND o.name <> mgr
                          AND public.core_apply_folder(o.setup, 'setup') = public.core_apply_folder(x, 'collection')
                          AND NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = o.setup));
  END IF;
  RETURN CASE WHEN s IS NOT NULL THEN jsonb_build_object('by', 'key', 'setup', s) END;
END$$;

-- The queued candidates of a find: the nodes queued under the keys ks that have t1 and every term of more, by the terms the drain will
-- write. The CASE keeps the order: the kind first, which opens no body, then the words, each looked for in the lower-cased body as a whole
-- word (what core_terms splits it into), so that a long body is never split. A word is letters, digits and _ only, so it is its own pattern.
-- The kind is read from the heads joined once, not asked record by record; a record without a head, and a kind that another JSON value can
-- also read as, are asked of core_kind_is. It is inlined into find (one SELECT, not SECURITY DEFINER), so it has no SET search_path, which
-- would keep it from that: every name in it is written with its schema, and what calls it sets the path.
CREATE OR REPLACE FUNCTION core_find_queued(ks uuid[], t1 text, more text[]) RETURNS TABLE (seq bigint, node uuid) LANGUAGE sql STABLE AS $$
  SELECT n.seq, n.id FROM public.node n LEFT JOIN public.node_head h ON h.node = n.id
   WHERE n.id IN (SELECT p.node FROM public.search_pending p WHERE p.key = ANY (ks))
     AND CASE WHEN EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 6) = '#kind:' AND NOT
                                CASE WHEN h.node IS NULL OR length(w.t) NOT BETWEEN 7 AND 100 OR substr(w.t, 7) ~ '^[-0-9{[]' OR substr(w.t, 7) IN ('true', 'false')
                                     THEN public.core_kind_is(n.id, substr(w.t, 7)) ELSE h.kind IS NOT DISTINCT FROM substr(w.t, 7) END) THEN false
              WHEN NOT EXISTS (SELECT 1 FROM unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') THEN true
              ELSE (SELECT bool_and(CASE WHEN strpos(y.b, w.t) = 0 THEN false ELSE y.b ~ ('(^|[^[:alnum:]_])' || w.t || '($|[^[:alnum:]_])') END)
                      FROM (SELECT lower(n.body) AS b OFFSET 0) y, unnest(ARRAY[t1] || more) w(t) WHERE left(w.t, 1) <> '#') END
$$;

-- ---- core_tally: the records find answers, grouped by time and by the values of fields
-- cond, kind        the set, as core_find reads it. It reads on past each scan bound until the index has no more or most_read records were
--                   judged: then `partial` is true
-- tp, u, hrs, bef   the time field, the unit (hour, day, week, month) and the window [now - bef - hrs, now - bef]. Every bucket is
--                   answered, empty ones with 0. No tp: one bucket
-- sp                at most 8 conditions; a record counts for each one it passes (split)
-- ofp, agg          one value over a field: count, sum, least, most, latest. A record whose value does not serve adds 1 to `skipped`
-- byp, byp2         group by one field's value, or by a pair; the most_groups greatest are answered, the rest folded into `other`
-- More buckets than `most`, or more cells than most_cells: 54000.
CREATE OR REPLACE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int,
                           ofp text[] DEFAULT NULL, agg text DEFAULT NULL, byp text[] DEFAULT NULL, most_groups int DEFAULT NULL,
                           most_cells int DEFAULT NULL, byp2 text[] DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; sqs bigint[] := '{}'; got uuid[]; gots bigint[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint;
        judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb; ncell bigint;
        vz jsonb := CASE agg WHEN 'count' THEN '0'::jsonb WHEN 'sum' THEN '"0"'::jsonb ELSE 'null'::jsonb END;   -- v of no node
        z0 jsonb; zv jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784))
     OR (ofp IS NULL) <> (agg IS NULL)
     OR (agg IS NOT NULL AND (agg NOT IN ('count', 'sum', 'least', 'most', 'latest') OR coalesce(cardinality(ofp), 0) NOT BETWEEN 1 AND 6))
     OR (byp IS NOT NULL AND (coalesce(cardinality(byp), 0) NOT BETWEEN 1 AND 6 OR coalesce(most_groups, 0) < 1 OR coalesce(most_cells, 0) < 1))
     OR (byp2 IS NOT NULL AND (byp IS NULL OR coalesce(cardinality(byp2), 0) NOT BETWEEN 1 AND 6))
     THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial).
  -- Each node's seq with it (find's own order: latest with no tp)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), coalesce(array_agg(f.seq) FILTER (WHERE f.id IS NOT NULL), '{}'),
           count(f.id)::int, (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, gots, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; sqs := sqs || gots; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  -- the whole count: core_find judged each of them, its rights too, in this same statement, so nothing is read a second time
  IF u IS NULL AND np = 0 AND ofp IS NULL AND byp IS NULL THEN
    RETURN (SELECT jsonb_build_object('buckets', jsonb_build_array(jsonb_build_object('at', NULL, 'n', q.n, 'split', '[]'::jsonb)), 'scanned', q.n, 'partial', cut)
              FROM (SELECT count(DISTINCT z.zi) AS n FROM unnest(ids) z(zi)) q);
  END IF;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  z0 := (SELECT coalesce(jsonb_agg(0), '[]'::jsonb) FROM generate_series(1, np));
  zv := (SELECT coalesce(jsonb_agg(vz), '[]'::jsonb) FROM generate_series(1, np));
  -- the count, grouped here: each node once, its time, each of sp, its group and value. core_find answers only what the caller may see, in
  -- this same statement; core_access is asked again only when sp reads facts, for those that only who may change the record reads (chg).
  -- A bucket's key is its time, or 'infinity' for the one bucket with no tp (answered at null), so every match below is an equality
  WITH q AS (SELECT z.zi, max(z.zs) AS sq FROM unnest(ids, sqs) z(zi, zs) GROUP BY z.zi),
  r AS (
    SELECT v.id, v.body, a.chg, q.sq,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM q JOIN public.node v ON v.id = q.zi
           LEFT JOIN public.core_access(CASE WHEN cardinality(fk) > 0 THEN ARRAY(SELECT q.zi FROM q) END) a ON a.id = q.zi),
  b AS (
    SELECT r.id, r.sq, r.e,
           CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') ELSE 'infinity'::timestamp END AS at,
           ARRAY(SELECT public.core_when_rec(public.core_rec_facts(r.j, r.id, fk, r.chg, res), r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h,
           CASE WHEN byp IS NOT NULL THEN r.j #>> byp END AS gv, CASE WHEN byp2 IS NOT NULL THEN r.j #>> byp2 END AS gv2,
           CASE WHEN ofp IS NOT NULL THEN r.j #> ofp END AS x
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  -- each node's group size first (a window over b itself), then the groups ranked on it: greatest n first, ties by value, null last
  bk AS (SELECT b.*, count(*) OVER (PARTITION BY b.at, b.gv, b.gv2) AS gk_n FROM b),
  bx AS (
    SELECT bk.*, CASE WHEN agg NOT IN ('count', 'latest') THEN coalesce(jsonb_typeof(bk.x) = 'number', false)
                      ELSE coalesce(jsonb_typeof(bk.x) <> 'null', false) END AS ok,
           CASE WHEN jsonb_typeof(bk.x) = 'number' THEN bk.x::numeric END AS xn,
           CASE WHEN byp IS NOT NULL THEN dense_rank() OVER (PARTITION BY bk.at ORDER BY bk.gk_n DESC, bk.gv COLLATE "C" NULLS LAST,
                                                                 bk.gv2 COLLATE "C" NULLS LAST) END AS rk
      FROM bk),
  ex AS (
    SELECT bx.*, l.lvl, l.gk, l.gk2, l.grk, p.i
      FROM bx
      CROSS JOIN LATERAL (SELECT 'b'::text AS lvl, NULL::text AS gk, NULL::text AS gk2, NULL::bigint AS grk
                          UNION ALL SELECT CASE WHEN bx.rk <= most_groups THEN 'g' ELSE 'o' END, CASE WHEN bx.rk <= most_groups THEN bx.gv END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.gv2 END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.rk END WHERE byp IS NOT NULL) l
      CROSS JOIN LATERAL (SELECT 0 AS i UNION ALL SELECT g.i FROM generate_series(1, np) g(i) WHERE bx.h[g.i] = 1) p),
  ag AS (
    SELECT ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i, count(*) AS n, max(ex.rk) AS mrk,
           CASE agg WHEN 'count' THEN to_jsonb(count(*) FILTER (WHERE ex.ok))
                    WHEN 'sum' THEN to_jsonb(coalesce(sum(ex.xn) FILTER (WHERE ex.ok), 0)::text)
                    WHEN 'most' THEN to_jsonb(max(ex.xn) FILTER (WHERE ex.ok)::text)
                    WHEN 'latest' THEN (array_agg(ex.x ORDER BY ex.e DESC NULLS LAST, CASE WHEN tp IS NULL THEN ex.sq END DESC NULLS LAST, ex.id DESC)
                                          FILTER (WHERE ex.ok))[1]
                    WHEN 'least' THEN to_jsonb(((array_agg(ex.xn ORDER BY ex.xn) FILTER (WHERE ex.ok))[1])::text) END AS v
      FROM ex GROUP BY ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i),
  rw AS (
    SELECT ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk, max(ag.n) FILTER (WHERE ag.i = 0) AS n, max(ag.mrk) AS mrk,
           (array_agg(ag.v) FILTER (WHERE ag.i = 0))[1] AS v,
           coalesce(jsonb_object_agg(ag.i::text, ag.n) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sn,
           coalesce(jsonb_object_agg(ag.i::text, coalesce(ag.v, 'null'::jsonb)) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sv
      FROM ag GROUP BY ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk),
  ro AS (
    SELECT rw.at, rw.lvl, rw.gk, rw.gk2, rw.grk, rw.n, rw.mrk,
           jsonb_build_object('n', rw.n) || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(rw.v, vz)) END AS nv,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sn -> g.i::text, '0'::jsonb) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sa,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sv -> g.i::text, vz) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sva
      FROM rw),
  -- a group's or other's split (and split_v) only with sp; a bucket's split always
  gs AS (
    SELECT ro.*, ro.nv || CASE WHEN np = 0 THEN '{}'::jsonb ELSE jsonb_build_object('split', ro.sa)
                            || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('split_v', ro.sva) END END AS o
      FROM ro WHERE ro.lvl <> 'b'),
  gj AS (SELECT gs.at, jsonb_agg(jsonb_build_object('value', gs.gk)
                                  || CASE WHEN byp2 IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value2', gs.gk2) END || gs.o ORDER BY gs.grk) AS groups,
                count(*) AS k
           FROM gs WHERE gs.lvl = 'g' GROUP BY gs.at),
  oj AS (SELECT gs.at, jsonb_build_object('groups', gs.mrk - most_groups) || gs.o AS o FROM gs WHERE gs.lvl = 'o'),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT 'infinity'::timestamp WHERE u IS NULL)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(
           jsonb_build_object('at', CASE WHEN u IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
                              'n', coalesce(tb.n, 0), 'split', coalesce(tb.sa, z0))
           || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(tb.nv -> 'v', vz), 'split_v', coalesce(tb.sva, zv)) END
           || CASE WHEN byp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(gj.groups, '[]'::jsonb)) END
           || CASE WHEN oj.o IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', oj.o) END ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
         || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM bx WHERE NOT bx.ok)) END,
         sum(greatest(1, coalesce(gj.k, 0) + CASE WHEN oj.o IS NULL THEN 0 ELSE 1 END))
    INTO out, ncell
    FROM s LEFT JOIN ro tb ON tb.at = s.at AND tb.lvl = 'b' LEFT JOIN gj ON gj.at = s.at LEFT JOIN oj ON oj.at = s.at;
  IF byp IS NOT NULL AND ncell > most_cells THEN
    RAISE EXCEPTION 'tally: more than % cells', most_cells USING ERRCODE = '54000';
  END IF;
  RETURN out;
END$$;

-- The tools of setups landed on the caller, a group it is in, or "all", whether or not the caller may read the setup itself.
CREATE OR REPLACE FUNCTION core_landed_tools() RETURNS TABLE (tid uuid, body text, rev int, sid uuid, landed_seq bigint, tv boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH ops AS MATERIALIZED (   -- core_declared's own: the operator's group's live members, or the operator alone while it has no person
    SELECT x.id FROM (SELECT public.core_operator_walk(NULL) AS id
                      UNION SELECT public.core_operator() WHERE NOT public.core_operator_remains(NULL)) x
     WHERE x.id IS NOT NULL AND public.core_is_operator_scope(nullif(current_setting('core.caller', true), '')::uuid)),
  ls AS MATERIALIZED (   -- the setups in force on the caller, its groups and "all", the current version on each scope only; none once it has ended
    SELECT g.dst AS sid, min(g.seq) AS seq FROM public.link g JOIN public.landed d ON d.scope = g.src AND d.setup = g.dst
     WHERE g.kind = 110 AND g.src = ANY (public.core_groups()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = g.dst)
     GROUP BY g.dst),
  k AS MATERIALIZED (   -- their tools, from the heads of kind Tool: a setup may hold very many records that are no tool
    SELECT h.node AS tid, f.dst AS sid
      FROM public.node_head h, LATERAL (SELECT l.dst FROM public.link l WHERE l.src = h.node AND l.kind = 5 OFFSET 0) f
     WHERE h.kind = 'Tool' AND f.dst IN (SELECT ls.sid FROM ls)   -- OFFSET 0: from each tool to its setups, never from a setup to all it holds
    UNION ALL   -- a record without a head, by its body: only until the heads are filled
    SELECT l.src, l.dst FROM ls JOIN public.link l ON l.dst = ls.sid AND l.kind = 5
     WHERE NOT (SELECT public.core_heads_filled()) AND NOT EXISTS (SELECT 1 FROM public.node_head h WHERE h.node = l.src)
       AND public.core_kind_of(l.src) = 'Tool')
  SELECT t.id, t.body, t.rev, ls.sid, ls.seq, coalesce(t.by IN (SELECT ops.id FROM ops), false)
    FROM k JOIN ls ON ls.sid = k.sid JOIN public.node t ON t.id = k.tid
   WHERE NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = t.id)
$$;

-- Could the window [lo, hi) of the change stream have changed anyone's list? The change listener asks once a tick, with no caller, and only
-- then are the lists made again. What can: a Tool, Setup or Collection edited, ended or brought back, a membership, a landing, and a filing
-- or a grant on a Tool or Setup or on something that holds one. Clocks that write no fact are the API's to watch.
-- What holds one is found once for the whole window, not once for each grant: from every Tool and Setup up to what they are in (h). A Tool or
-- a Setup is any record whose text holds the word, as the two indexes on the text have it: a record that only mentions it says yes too.
CREATE OR REPLACE FUNCTION core_tools_moved(lo numeric, hi numeric) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.fact f
     WHERE lo IS NOT NULL AND hi IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.source = 'core'),
  h AS MATERIALIZED (   -- what was filed or granted and has something in it
    SELECT DISTINCT f.node FROM f
     WHERE ((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
       AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = f.node AND c.kind = 5))
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%')))
    OR (EXISTS (SELECT 1 FROM h) AND EXISTS (   -- one meeting of two lists; OFFSET 0: from each Tool or Setup up, never from a collection to all it holds
          SELECT h.node FROM h
          INTERSECT
          SELECT up.anc FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                              UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%') t,
                 LATERAL (SELECT c.anc FROM public.closure c WHERE c.node = t.id AND c.kind = 5 OFFSET 0) up))
$$;

-- One row for each strict type and refusing kind of the release: how many live records there are, and which do not fit. What the release writes
-- itself is not counted. The kind goes into record_head as a value: as a condition of a join it would read every record that has no head yet.
-- The records are those of core_release_ready, and what it asked is not asked again: before a setup is landed it leaves a kind refusing only when
-- core_release_waits found no record that the kind refuses, so here only the type is left to ask (shown). It does not ask that of a setup in
-- force, nor of a record written once: for those the kind is asked here.
CREATE OR REPLACE FUNCTION core_release_fit(recs public.core_release_record[]) RETURNS TABLE (kind text, records bigint, misfits jsonb) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH d AS MATERIALIZED (
    SELECT r.body->>'name' AS kind, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Type'))->0 AS t, (jsonb_agg(r.body) FILTER (WHERE r.body->>'kind' = 'Kind'))->0 AS k,
           (array_agg(r.once IS NOT TRUE) FILTER (WHERE r.body->>'kind' = 'Kind'))[1] AND NOT EXISTS (SELECT 1 FROM public.landed l
              WHERE l.setup = (SELECT s.id FROM unnest(recs) s WHERE s.body->>'kind' = 'Setup' LIMIT 1) AND l.scope = '00000000-0000-0000-0000-000000000001') AS shown
      FROM unnest(recs) r WHERE r.body->>'name' IS NOT NULL AND ((r.body->>'kind' = 'Type' AND r.body->'strict' = 'true') OR (r.body->>'kind' = 'Kind' AND r.body->>'mode' = 'refuse' AND r.body->>'shape' = 'Kind/2'))
     GROUP BY 1),
  mine AS MATERIALIZED (SELECT r.id FROM unnest(recs) r),
  x AS MATERIALIZED (SELECT d.kind, d.t, CASE WHEN d.shown THEN NULL ELSE d.k END AS k, n.id, n.body FROM d CROSS JOIN LATERAL (SELECT r.node FROM public.record_head r WHERE r.kind = d.kind OFFSET 0) h JOIN public.node n ON n.id = h.node
                      WHERE NOT EXISTS (SELECT 1 FROM public.node_end z WHERE z.node = n.id) AND n.id NOT IN (SELECT mine.id FROM mine)
                        AND public.core_may_see(n.id) AND public.core_release_stage(n.id) IS NULL OFFSET 0),
  m AS MATERIALIZED (SELECT x.kind, x.id, CASE WHEN x.t IS NOT NULL OR x.k IS NOT NULL THEN public.core_release_misses(public.b2_json(x.body), x.t, x.k) END AS why FROM x)
  SELECT d.kind, count(m.id), coalesce(jsonb_agg(jsonb_build_object('id', m.id, 'why', to_jsonb(m.why[1:5])) ORDER BY m.id) FILTER (WHERE cardinality(m.why) > 0), '[]')
    FROM d LEFT JOIN m ON m.kind = d.kind GROUP BY d.kind $$;

-- What changes, by key. A version whose setup stood here already and is not in force comes into force with everything that is filed in it, though
-- not a letter of it changes: the landing takes every record filed there, whoever filed it and ended ones too. So each is said, those of the
-- release as each is said of a version whose filings are new, and the others by the key they have in the caller's names, else by their id; of
-- those the caller may not see, only how many there are.
CREATE OR REPLACE FUNCTION core_release_changes(pkg text, recs public.core_release_record[], p jsonb) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH waits AS MATERIALIZED (SELECT DISTINCT l.src AS id FROM public.link l WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean
                  AND EXISTS (SELECT 1 FROM jsonb_array_elements(p->'plan') s WHERE s->>'id' = p->>'setup' AND s->>'state' <> 'create')),
  others AS MATERIALIZED (SELECT w.id, public.core_may_see(w.id) AS seen FROM waits w WHERE NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.id = w.id))
  SELECT coalesce(jsonb_agg(jsonb_build_object('package', pkg, 'key', z.key, 'change', z.change) ORDER BY z.o, z.n, z.key), '[]') FROM (
    SELECT r.sent AS key, CASE WHEN e->>'state' = 'create' OR (e->>'unend')::boolean THEN 'new' ELSE 'changed' END AS change, 0 AS o, r.o AS n
      FROM jsonb_array_elements((p->'plan') || (p->'beside')) e JOIN unnest(recs) r ON r.id::text = e->>'id'
     WHERE e->>'state' <> 'same' OR (e->>'unend')::boolean OR e->'links' <> '[]' OR e->'grants' <> '[]'
        OR r.id IN (SELECT w.id FROM waits w) OR (e->>'id' = p->>'setup' AND (p->>'landing')::boolean)
    UNION ALL SELECT coalesce((SELECT f.body->>'key' FROM public.fact f WHERE f.node = x.id AND f.source = 'core' AND f.body->>'op' = 'node.create'
                                  AND public.core_release_key(public.core_caller(), f.body->>'key') = x.id AND NOT EXISTS (SELECT 1 FROM unnest(recs) r WHERE r.sent = f.body->>'key') LIMIT 1), x.id::text),
                     'changed', 1, 0 FROM others x WHERE x.seen
    UNION ALL SELECT 'records filed in it that you may not see: ' || count(*), 'changed', 2, 0 FROM others x WHERE NOT x.seen HAVING count(*) > 0
    UNION ALL SELECT coalesce(e->>'key', e->>'id'), 'gone', 3, n FROM jsonb_array_elements(p->'ended') WITH ORDINALITY x(e, n)) z $$;

-- ---- The call
CREATE OR REPLACE FUNCTION core_apply(releases json, looked_at text DEFAULT NULL, only_try boolean DEFAULT false, only_these text[] DEFAULT NULL) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
DECLARE me uuid := public.core_caller(); every public.core_release_record[]; parts public.core_release_part[]; made_in int[]; heads jsonb; recs public.core_release_record[]; about jsonb; made uuid[]; r record; p jsonb; mgr text; locked boolean := false; looked boolean := false; w jsonb; late jsonb := '[]'; waits jsonb;
        changes jsonb := '[]'; access jsonb := '[]'; fit jsonb := '[]'; marked jsonb := '[]'; ways jsonb := '[]'; deeper jsonb := '[]'; answer jsonb; kinds text[];
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(me) THEN
    RAISE EXCEPTION 'apply is the operator''s: a member of the operator''s group, acting for itself' USING ERRCODE = '42501';
  END IF;
  IF (looked_at IS NOT NULL)::int + coalesce(only_try, false)::int + (only_these IS NOT NULL)::int <> 1 THEN
    RAISE EXCEPTION 'say one of three: only try, the digest that was looked at, or the kinds of change that may happen' USING ERRCODE = '22023';
  END IF;
  IF looked_at !~ '^[0-9a-f]{64}$' OR cardinality(only_these) = 0 OR NOT only_these <@ ARRAY['new', 'changed', 'gone', 'gains', 'loses', 'misfits'] THEN
    RAISE EXCEPTION 'a digest is 64 hex digits, and the kinds of change are new, changed, gone, gains, loses and misfits' USING ERRCODE = '22023';
  END IF;
  PERFORM public.core_release_shape(releases);
  heads := (SELECT jsonb_agg(jsonb_build_object('package', e->>'package', 'version', e->>'version', 'uses', coalesce(e->'uses', '{}'), 'source', e->'source', 'ends', json_array_length(e->'records') = 0) ORDER BY o)
              FROM json_array_elements(releases) WITH ORDINALITY j(e, o));                -- the request without its records
  -- one at a time for each package, before any other lock; then one at a time for the names that are the whole brain's
  FOR mgr IN SELECT e->>'package' FROM jsonb_array_elements(heads) e ORDER BY 1 LOOP
    PERFORM pg_advisory_xact_lock(20261217, hashtext('apply:' || mgr));
  END LOOP;
  PERFORM pg_advisory_xact_lock(20261217, hashtext('apply'));
  every := public.core_release_read(me, releases);
  SELECT x.sent INTO mgr FROM unnest(every) x WHERE (x.body->>'kind' = 'Setup' AND x.body->>'name' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR (x.body->>'kind' IN ('Installed', 'PackageRelease') AND x.body->>'package' IS DISTINCT FROM heads->(x.rel - 1)->>'package')
     OR EXISTS (SELECT 1 FROM public.node n, public.b2_json(n.body) b WHERE n.id = x.id AND b->>'kind' IN ('Setup', 'Installed', 'PackageRelease')   -- what stands there now
                  AND CASE b->>'kind' WHEN 'Setup' THEN b->>'name' ELSE b->>'package' END <> heads->(x.rel - 1)->>'package') LIMIT 1;
  IF FOUND THEN RAISE EXCEPTION 'the record % is another package''s: each names the package of its release', left(mgr, 80) USING ERRCODE = '22023'; END IF;
  SELECT array_agg(x.id ORDER BY i), array_agg(x.rel ORDER BY i) INTO made, made_in FROM unnest(every) WITH ORDINALITY x(rel, o, sent, key, space, id, said, body, links, grants, names, once, owns, closed, i);
  made := coalesce(made, '{}');
  parts := ARRAY(SELECT ROW(h.o, coalesce(y.recs, '{}'))::public.core_release_part FROM generate_series(1, jsonb_array_length(heads)) h(o)
                   LEFT JOIN (SELECT x.rel, array_agg(x ORDER BY x.o) AS recs FROM unnest(every) x GROUP BY x.rel) y ON y.rel = h.o ORDER BY h.o);
  every := NULL;
  SELECT jsonb_object_agg(e->>'package', jsonb_build_object('version', e->'version', 'ends', e->'ends', 'uses', e->'uses', 'names', public.core_release_declares(coalesce(y.release, '{}'), y.installed), 'declares', y.declares))
    INTO about FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) CROSS JOIN LATERAL (
      SELECT (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'PackageRelease'))[1] AS release, (array_agg(x.body) FILTER (WHERE x.body->>'kind' = 'Installed'))[1] AS installed,
             (SELECT coalesce(jsonb_agg(DISTINCT k), '[]') FROM unnest(parts[j.o].recs) x CROSS JOIN LATERAL (
                SELECT x.body->>'key' WHERE x.body->>'kind' = 'GlobalDeclaration'
                UNION SELECT jsonb_object_keys(x.body->'declares') WHERE x.body->>'kind' = 'Installed' AND jsonb_typeof(x.body->'declares') = 'object') d(k) WHERE k IS NOT NULL) AS declares
        FROM unnest(parts[j.o].recs) x) y;
  BEGIN
    FOR r IN SELECT o, e->>'package' AS pkg, e->>'version' AS ver, e->'uses' AS uses, nullif(e->'source', 'null') AS source FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
      recs := parts[r.o].recs;
      SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.what, c.name, c.why), '[]') INTO w FROM (
        SELECT * FROM public.core_release_needs(me, r.pkg, r.uses, recs, about, made)
        UNION SELECT * FROM public.core_release_older(me, r.pkg, r.ver, recs) WHERE cardinality(recs) > 0
        UNION SELECT 'older', r.ver, format('%s is in force in version %s', r.pkg, coalesce(i->>'version', 'none')) FROM public.core_release_body(me, 'installed:' || lower(r.pkg)) i
               WHERE cardinality(recs) = 0 AND i->>'version' <> r.ver
        UNION SELECT * FROM public.core_release_taken(me, r.pkg, recs, about) WHERE cardinality(recs) > 0
        UNION SELECT * FROM public.core_release_declared(r.pkg, recs, about)
        UNION SELECT * FROM public.core_release_never_runs(me, recs, made)
        UNION SELECT * FROM public.core_release_open(me, recs)
        UNION SELECT * FROM public.core_release_adopts(me, r.pkg, recs)) c;
      IF cardinality(recs) = 0 THEN p := public.core_release_leaves_with(me, r.pkg, r.ver);
      ELSE
        waits := public.core_release_waiting(recs, made, made_in);
        late := late || (SELECT coalesce(jsonb_agg(x || jsonb_build_object('package', r.pkg, 'state', 'same')), '[]') FROM jsonb_array_elements(waits) x);
        recs := public.core_release_ready(me, r.pkg, r.ver, public.core_release_until_then(recs, waits));
        p := public.core_release_plan(me, r.pkg, r.ver, recs);
        w := w || coalesce((SELECT jsonb_agg(x) FROM jsonb_array_elements(p->'ways') x WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(w) y WHERE y->>'what' = 'taken' AND y->>'name' = x->>'name')), '[]');
      END IF;
      ways := ways || w || coalesce(p->'held', '[]');
      CONTINUE WHEN jsonb_array_length(p->'ways') > 0;
      changes := changes || public.core_release_changes(r.pkg, recs, p);
      access := access || public.core_release_access(me, recs, p);
      fit := fit || coalesce((SELECT jsonb_agg(jsonb_build_object('kind', f->'kind', 'records', f->'records', 'misfits', jsonb_array_length(f->'misfits'), 'why', f#>'{misfits,0,why,0}') ORDER BY f->>'kind')
                                FROM jsonb_array_elements(p->'fit') f), '[]');
      marked := marked || coalesce((SELECT jsonb_agg(jsonb_build_object('package', r.pkg, 'record', m->'id', 'stage', m->'stage', 'why', m->'why') ORDER BY o) FROM jsonb_array_elements(p->'marks' || coalesce(p->'passed', '[]')) WITH ORDINALITY x(m, o)), '[]');
      -- not said, and part of the digest: the texts, the revisions they replace and every link. How many records a kind has is said and no
      -- part of it: a record saved meanwhile that fits changes nothing here
      -- And what is filed already in a setup that comes into force, whoever may see it: which records, and which revision of each
      deeper := deeper || jsonb_build_object('filed', (SELECT jsonb_agg(DISTINCT jsonb_build_array(n.id, n.rev)) FROM public.link l JOIN public.node n ON n.id = l.src WHERE l.dst = (p->>'setup')::uuid AND l.kind = 5 AND (p->>'landing')::boolean),
                                             'plan', p || jsonb_build_object('fit', public.core_release_uncounted(p->'fit')), 'texts', (SELECT jsonb_agg(encode(sha256(convert_to(x.said, 'UTF8')), 'hex') ORDER BY x.o) FROM unnest(recs) x JOIN jsonb_array_elements((p->'plan') || (p->'beside')) e
                                                                    ON e->>'id' = x.id::text AND e->>'state' IN ('create', 'edit')));
      CONTINUE WHEN jsonb_array_length(ways) > 0;                                      -- judged to the end, and written no further
      IF NOT locked AND (p->'plan' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)' OR p->'beside' @? '$[*] ? (@.state != "same" || @.unend == true || @.links.size() > 0 || @.grants.size() > 0)'
           OR (p->>'landing')::boolean OR jsonb_array_length((p->'ended') || (p->'dropped') || (p->'again') || (p->'marks')) > 0) THEN
        PERFORM public.core_kind_locks('{1,5,110}', '{}'); locked := true;
      END IF;
      PERFORM public.core_release_do(me, r.pkg, r.ver, recs, p, r.source);
    END LOOP;
    IF jsonb_array_length(ways) = 0 AND late <> '[]' THEN                             -- both ends are there now
      access := access || public.core_release_access(me, '{}', jsonb_build_object('plan', late, 'beside', '[]'::jsonb, 'again', '[]'::jsonb, 'moved', '[]'::jsonb, 'dropped', '[]'::jsonb, 'taken', '[]'::jsonb));
      changes := changes || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', x->'package', 'key', x->'key', 'change', 'changed') ORDER BY o), '[]') FROM jsonb_array_elements(late) WITH ORDINALITY z(x, o)
                              WHERE NOT changes @> jsonb_build_array(jsonb_build_object('package', x->'package', 'key', x->'key')));
      deeper := deeper || jsonb_build_object('late', late);
      PERFORM public.core_release_link(public.core_release_adds(late));
    END IF;
    IF jsonb_array_length(ways) = 0 THEN                                              -- asked of what is there now
      FOR r IN SELECT o, e->>'package' AS pkg FROM jsonb_array_elements(heads) WITH ORDINALITY j(e, o) ORDER BY o LOOP
        ways := ways || (SELECT coalesce(jsonb_agg(jsonb_build_object('package', r.pkg, 'what', c.what, 'name', c.name, 'why', c.why) ORDER BY c.name, c.why), '[]')
                           FROM public.core_release_never_runs(me, parts[r.o].recs, '{}') c);
      END LOOP;
    END IF;
    answer := jsonb_build_object('changes', changes, 'access', access, 'fit', fit, 'marked', marked, 'in_the_way', ways);
    answer := answer || jsonb_build_object('digest', encode(sha256(convert_to((answer || jsonb_build_object('fit', public.core_release_uncounted(fit), 'deeper', deeper))::text, 'UTF8')), 'hex'));
    IF only_try THEN looked := true; RAISE EXCEPTION 'looked' USING ERRCODE = '22023'; END IF;
  EXCEPTION WHEN SQLSTATE '22023' THEN                       -- everything the look wrote is taken back
    IF looked THEN RETURN answer || '{"dry_run": true}'; END IF;
    RAISE;
  END;
  IF looked_at <> answer->>'digest' THEN
    RAISE EXCEPTION 'what would happen is not what was looked at: look again' USING ERRCODE = '23514', CONSTRAINT = 'apply_changed_since', DETAIL = answer::text;
  ELSIF jsonb_array_length(ways) > 0 THEN
    RAISE EXCEPTION 'it cannot go in: %', (SELECT string_agg(format('%s: %s', x->>'package', x->>'why'), '; ') FROM jsonb_array_elements(ways) x)
      USING ERRCODE = '23514', CONSTRAINT = 'apply_in_the_way', DETAIL = answer::text;
  ELSIF only_these IS NOT NULL THEN
    kinds := ARRAY(SELECT DISTINCT k FROM (SELECT x->>'change' FROM jsonb_array_elements(changes) x UNION SELECT x->>'moves' FROM jsonb_array_elements(access) x
                                           UNION SELECT 'misfits' WHERE marked @? '$[*] ? (@.stage != "passed by")'
                                              OR ((changes <> '[]' OR access <> '[]') AND EXISTS (SELECT 1 FROM jsonb_array_elements(fit) f WHERE (f->>'misfits')::bigint * 10 > (f->>'records')::bigint))) z(k) WHERE k <> ALL (only_these) ORDER BY 1);
    IF cardinality(kinds) > 0 THEN
      RAISE EXCEPTION 'more would happen than was named: %', array_to_string(kinds, ', ') USING ERRCODE = '23514', CONSTRAINT = 'apply_not_only_these', DETAIL = answer::text;
    END IF;
  END IF;
  IF locked THEN PERFORM public.core_statistics(); END IF;
  RETURN answer;
END$$;

-- Every _check function of the core, with how many faults each finds; then the counts that are no fault.
CREATE OR REPLACE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint; m bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault: live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
  -- listed, not a fault: people deleted before their delete took their sign-in's record too; it still holds the verified email
  name := 'core_deleted_sign_ins'; faults := (SELECT count(*) FROM (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase') g
     WHERE EXISTS (SELECT 1 FROM public.fact v WHERE v.node = public.core_key_id_of(public.core_operator(), 'identity:' || g.node)
                      AND v.source = 'signin' AND v.body->>'kind' = 'verified_email')); RETURN NEXT;
  -- a number, not a fault: how many people signed in by the open sign-up, by their budget records; no id
  name := 'core_open_people_count'; faults := (SELECT count(*) FROM public.record_head h JOIN public.node n ON n.id = h.node
     WHERE h.kind = 'Budget' AND n.id = public.core_key_id_of(public.core_operator(), 'node-budget:' || (public.b2_json(n.body)->>'of'))); RETURN NEXT;
  -- numbers, not faults: records an erase left that nobody may change for good, and of them those read only by rights that end
  SELECT x.locked, x.timed INTO n, m FROM public.core_stranded() x;
  name := 'core_stranded_count'; faults := n; RETURN NEXT;
  name := 'core_stranded_timed_count'; faults := m; RETURN NEXT;
  -- and what was given under rights that have run out since, and still stands
  name := 'core_lapse_count'; faults := public.core_lapse_count(); RETURN NEXT;
  -- a number, not a fault: places of makers an erase took that a living holder of change could take, for core_creator_repair
  name := 'core_creator_count'; faults := public.core_creator_count(); RETURN NEXT;
  -- a number, not a fault: rights a declaration gave that still stand and that no declaration names now. It reads the table of those rights
  name := 'core_declared_left_count'; faults := public.core_declared_left_count(); RETURN NEXT;
  -- a number, not a fault: permissions that are over while sight given through them still stands, for core_sight_left_repair. It reads the
  -- marks of such sight by their kind, and for each its newest mark, its link and its permission
  name := 'core_sight_left_count'; faults := (SELECT count(*) FROM public.core_sight_left()); RETURN NEXT;
END$$;

REVOKE ALL ON FUNCTION core_account_made(uuid, uuid), core_right_ended(uuid, uuid, smallint), core_is_permission(uuid), core_sight_left(), core_sight_left_repair(), core_declared_left_count() FROM PUBLIC;
