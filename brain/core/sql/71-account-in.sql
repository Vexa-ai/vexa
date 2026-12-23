-- core/sql/71-account-in.sql · schema step 67 (12 Dec 2026): a new account's node filed `in` a collection its declaration names.
-- A new account's declaration (the key read below) may carry "in": [<collection id>, ...] (at most 4). Sign-in writes the node at <key> in the Person's own account
-- group's key space and the rights the entry names (signin.account_nodes); the `in` link from that node to a collection needs change
-- on the collection (link_rights), which the Person lacks, so it is written here, as the Person, only when filing gives nobody
-- a right they did not already get from the same entry's declared rights:
--   * the target is named in that landed declaration (core_declarations(): public, landed by the operator);
--   * the target's body kind is Collection, it is not ended, not a person and not a group;
--   * every live see or change holder on the target and on every collection it is in (kinds 2 and 3, unexpired) is one of the entry's
--     rights groups (its rights and each account.right:<key>:<group>), and a holder of change there is given change by the entry
--     (sight through a container is see; change through a container is change: 05-access.sql);
--   * the source is the node at <key> in the Person's own account group's key space, the Person made it, it is not ended, and it is
--     not a person or a group; the Person may change it, is not ended and is not a bounded caller.
-- Only kind 5, only that source. The link is the Person's (link.by), so the sweep leaves it (the creator's own filing, 27-filing).
-- Depth stays the depth trigger's (04-closure.sql); the B2 checks and every other link trigger still judge the insert; only link_rights' "change
-- on the collection" is replaced by the check above, through the owner's one-transaction mark (core_sweeping, as core_filing_repair).
-- core_account_in_why(person, key, target): NULL when the target may be filed (person NULL: the declaration alone), else why not;
-- it judges only a target the declaration names. core_account_in(person, key, target): 'filed', 'there' (a live link already), or why
-- not; nothing written then. Called by the Person (sign-in) or by a member of the operator's group for a Person (the backfill,
-- connections.rights_all), as core_account_rights. The core names no kind of record or key here: only what is declared.
SET ROLE core_owner;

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
     OR EXISTS (SELECT 1 FROM public.link l WHERE l.dst = n AND l.kind = 1) THEN RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', person::text, true);
  IF NOT public.core_may_change(n) THEN PERFORM set_config('core.caller', coalesce(was, ''), true); RETURN 'not the account''s node'; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN NULL;
END$$;

CREATE FUNCTION core_account_in(person uuid, k text, target uuid) RETURNS text LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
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
END$$;

REVOKE EXECUTE ON FUNCTION core_account_in_why(uuid, text, uuid), core_account_in(uuid, text, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_account_in_why(uuid, text, uuid), core_account_in(uuid, text, uuid) TO core_app;
