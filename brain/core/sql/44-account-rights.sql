-- core/sql/44-account-rights.sql · schema step 32 on the live line (2 Dec 2026): a settings revision reaches every existing Person.
-- values.new_account declares nodes in a Person's own Group's key space and the rights other Groups have on them; sign-in writes them,
-- as the Person, when the key is missing, and never again. A revision that adds a right (1 Dec 18:49Z) so never reached a node made
-- before it, and that Group could file nothing there (observed 2 Dec on a live deployment).
-- core_identities(): every identity, to the operator only. core_account_rights(person, entries): for one Person, each declared right
-- missing on a node of theirs that exists is added as that Person (the authority sign-in uses); only added, none taken away; one the
-- core refuses is left as it is. Each added link is recorded on its node (link.add). The worker calls it for every identity when
-- the declaration differs from the one last applied (connections.declared_pass).
SET ROLE core_owner;

CREATE FUNCTION core_identities() RETURNS SETOF uuid LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_operator() IS NULL OR public.core_caller() IS DISTINCT FROM public.core_operator() THEN
    RAISE EXCEPTION 'only the operator lists the identities' USING ERRCODE = '42501';
  END IF;
  RETURN QUERY SELECT i.id FROM public.core_identity i ORDER BY i.id;
END$$;

CREATE FUNCTION core_account_rights(person uuid, entries jsonb) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); g uuid; n uuid; e jsonb; r jsonb;
        holder uuid; k smallint; added integer := 0;
BEGIN
  IF op IS NULL OR public.core_caller() IS DISTINCT FROM op THEN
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
      PERFORM set_config('core.caller', op::text, true);
      holder := public.core_key_id(r->>'group');                  -- the Group's seed node: the operator's node at that key
      PERFORM set_config('core.caller', person::text, true);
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

REVOKE EXECUTE ON FUNCTION core_identities(), core_account_rights(uuid, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_identities(), core_account_rights(uuid, jsonb) TO core_app;
