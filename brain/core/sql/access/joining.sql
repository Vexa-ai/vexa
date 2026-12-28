-- Joining a group, and what a new account starts with.
-- A member link needs change on both ends. When two people hold the two ends there are two ways, and neither gives the group a right
-- over the person:
--   consent   the person writes a fact on their own node, source `consent`: {consent: member, group, until}, at most 7 days ahead; a
--             holder of change on the group then adds the member link, once
--   passes    both sign the same content; the API checks the signatures and calls core_join, which adds the link as both
SET ROLE core_owner;

-- The walls admit a member link only with change on both ends, so a consent join goes through here: exactly one member link, inserted as the
-- owner. link_rights still decides, with the caller the API set.
CREATE FUNCTION core_member_add(person uuid, grp uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_caller();
  INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
END$$;

CREATE TABLE core_pass (xid xid8 NOT NULL, person uuid NOT NULL);   -- core_join's signed pass, for one transaction: the person who signed, and the group
-- Inside one transaction the end's holder a gives b change on a's end, b adds the member link under the ordinary rules, and b gives the
-- grant up. Nobody else ever sees that grant; the record keeps all three acts. The database trusts the API for the signatures.
CREATE FUNCTION core_join(person uuid, grp uuid, a uuid, b uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); x uuid; y uuid; ok_ab boolean; ok_ba boolean;
BEGIN
  IF me IS DISTINCT FROM a AND me IS DISTINCT FROM b THEN RAISE EXCEPTION 'the caller is neither signer' USING ERRCODE = '42501'; END IF;
  PERFORM set_config('core.caller', a::text, true); ok_ab := public.core_may_change(person); ok_ba := public.core_may_change(grp);
  PERFORM set_config('core.caller', b::text, true); ok_ab := ok_ab AND public.core_may_change(grp); ok_ba := ok_ba AND public.core_may_change(person);
  IF ok_ab THEN x := a; y := b;
  ELSIF ok_ba THEN x := b; y := a;
  ELSE PERFORM set_config('core.caller', me::text, true);
       RAISE EXCEPTION 'the two presses do not hold change on both ends' USING ERRCODE = '42501';
  END IF;
  IF x = person THEN INSERT INTO public.core_pass VALUES (pg_current_xact_id(), person); END IF;
  INSERT INTO public.core_pass VALUES (pg_current_xact_id(), grp);   -- both have signed: an open person's session may add these links (core_rules)
  IF x = y THEN
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSIF EXISTS (SELECT 1 FROM public.link WHERE src = y AND dst = person AND kind = 3) THEN
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
  ELSE
    PERFORM set_config('core.caller', x::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (y, person, 3);
    PERFORM set_config('core.caller', y::text, true);
    INSERT INTO public.link (src, dst, kind) VALUES (person, grp, 1);
    PERFORM set_config('core.caller', x::text, true);
    DELETE FROM public.link WHERE src = y AND dst = person AND kind = 3;
  END IF;
  DELETE FROM public.core_pass WHERE xid = pg_current_xact_id();
  PERFORM set_config('core.caller', me::text, true);
END$$;

-- ---- A new account's nodes and rights
-- The rights core_account_rights gave: the link it wrote, by its number (link.seq). A link somebody gave by hand is not in it, not even one
-- given again after this one ended, as that has a number of its own. No login reads it.
CREATE TABLE core_declared_right (
  node   uuid NOT NULL,                   -- no key to node: the erase takes a deleted record's rows out itself (erase/erase.sql)
  holder uuid NOT NULL,
  kind   smallint NOT NULL,
  link   bigint NOT NULL,
  PRIMARY KEY (node, holder, kind));
ALTER TABLE core_declared_right ENABLE ROW LEVEL SECURITY;

-- The nodes a declaration made for a person at their sign-in or a later pass: one row each, written by the write that makes the node, whatever
-- becomes of its filing and rights. No login reads or writes it; core_account_mark adds a row, and nothing changes one.
CREATE TABLE core_declared_node (
  node uuid PRIMARY KEY);                 -- no key to node: the erase takes the row out
ALTER TABLE core_declared_node ENABLE ROW LEVEL SECURITY;

-- Marks the caller's own node at key k as made by the declaration account.new:<k>. Sign-in calls it in the write that makes the node, right
-- after the node and its rights. It is refused unless that declaration is in force, the caller made the node, and in this same transaction: a
-- node that was there before is never marked.
CREATE FUNCTION core_account_mark(k text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); n uuid;
BEGIN
  IF public.core_caller_ended() OR public.core_bounded_until() IS NOT NULL THEN
    RAISE EXCEPTION 'only the Person itself marks its account node' USING ERRCODE = '42501';
  END IF;
  IF k IS NULL OR NOT EXISTS (SELECT 1 FROM public.core_declarations() x WHERE x.key = 'account.new:' || k) THEN
    RAISE EXCEPTION 'no declaration in force makes a node at this key' USING ERRCODE = '42501';
  END IF;
  n := public.core_space_key_id(public.core_key_id_of(me, 'account-group:' || me::text), k);
  IF NOT public.core_made_here(n) OR NOT EXISTS (SELECT 1 FROM public.core_creator c WHERE c.node = n AND c.holder = me) THEN
    RAISE EXCEPTION 'the node at this key was not made by this write' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.core_declared_node VALUES (n) ON CONFLICT DO NOTHING;
END$$;

-- Whether a declaration made the person's node n: its mark says so (core_declared_node). A node with no mark was not made by one.
CREATE FUNCTION core_account_made(person uuid, n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_declared_node d WHERE d.node = n) $$;

-- Whether holder once had a right of kind k on n that was taken away: its row of rights in force (access/right-ends.sql). Only member, see,
-- change and owner rights end that way; any other kind answers no.
CREATE FUNCTION core_right_ended(p_holder uuid, n uuid, k smallint) RETURNS boolean LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN EXISTS (SELECT 1 FROM public.right_end r WHERE r.holder = p_holder AND r.node = n AND r.kind = k AND r.removed_at IS NOT NULL);
END$$;

-- For one person, as that person: each declared right that is missing on a node a declaration made for them is added. A right that was there and
-- was ended is not given again, whoever gave it and whoever ended it, and a node the person made at a declared key is left as it is. One this
-- function gave that the entry no longer declares stays, and is counted in a notice. A right somebody gave by hand stays, declared or not. A
-- right names its Group by id; one named otherwise is not given. -> how many rights were added
CREATE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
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
      IF k IS NULL OR NOT pg_input_is_valid(r->>'group', 'uuid') THEN whole := false; CONTINUE; END IF;
      holder := (r->>'group')::uuid;
      declared := declared || (holder || ' ' || k);
      CONTINUE WHEN EXISTS (SELECT 1 FROM public.link l WHERE l.src = holder AND l.dst = n AND l.kind = k AND (l.until IS NULL OR l.until > now()));
      CONTINUE WHEN public.core_right_ended(holder, n, k);
      BEGIN
        INSERT INTO public.link (src, dst, kind) VALUES (holder, n, k) RETURNING seq INTO s;   -- as the Person: the rules judge it as at sign-in
        INSERT INTO public.core_declared_right VALUES (n, holder, k, s)
          ON CONFLICT ON CONSTRAINT core_declared_right_pkey DO UPDATE SET link = excluded.link;
        changed := changed + 1;
      EXCEPTION WHEN insufficient_privilege OR check_violation OR foreign_key_violation THEN NULL;   -- refused (the rules, a Group not seeded): left as it is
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
CREATE FUNCTION core_account_in_why(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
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

CREATE FUNCTION core_account_in(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); was text := current_setting('core.caller', true); why text; n uuid; opened boolean;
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
    opened := public.core_sweep_begin();
    PERFORM set_config('core.caller', person::text, true);         -- the Person's link (link.by), as at sign-in
    INSERT INTO public.link (src, dst, kind) VALUES (n, target, 5);
    PERFORM set_config('core.caller', coalesce(was, ''), true);
    PERFORM public.core_sweep_end(opened);
  EXCEPTION WHEN insufficient_privilege OR check_violation OR foreign_key_violation OR unique_violation OR raise_exception THEN
                                                                   -- a refusal (the depth trigger, a check of its kind, ...): nothing written,
                                                                   -- the mark undone with it. A lock timeout or a deadlock is raised
    RETURN 'refused: ' || CASE SQLSTATE WHEN '42501' THEN 'not allowed by the rights or the rules' WHEN '23514' THEN 'against a law of links'
                                         ELSE 'not allowed' END;        -- the reason, never the message: it names ids
  END;
  RETURN 'filed';
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_member_add(uuid, uuid), core_join(uuid, uuid, uuid, uuid), core_account_rights(uuid, jsonb), core_account_mark(text),
  core_account_in_why(uuid, text, uuid), core_account_in(uuid, text, uuid)
 TO core_app;
