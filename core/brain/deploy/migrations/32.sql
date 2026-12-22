-- deploy/migrations/32.sql · step 31 -> 32 (core/sql/44-account-rights.sql): a settings revision reaches every existing account. Two
-- functions, core_identities() and core_account_rights(person, entries), both callable by the operator only; no table, column, index
-- or policy is touched and nothing is stored, so code of step 19..31 runs on it unchanged. Undo: DROP FUNCTION both.
-- from_sql: 214dadb6dd3f44d6
-- compat_min: 19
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
