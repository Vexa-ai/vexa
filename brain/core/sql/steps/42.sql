-- deploy/migrations/42.sql · step 41 -> 42 (core/sql/54-worker-id.sql, W3): the worker's own identity, as structure only. Nothing is
-- written by this step (nodata): one table, the functions of 54 and core_worker_record replaced in place. The identity at the
-- operator's key core:worker, its core_worker_id entry and change on worker:queue, worker:stops and worker:automations are made by
-- core_worker_ensure(), which brain-api calls at start (listen.py's leader, worker.py on()); the worker starts only after it. Until
-- then core_worker() is NULL and core_worker_record keeps the step-25 condition (the operator writes worker records), so code of step 19
-- on runs on it unchanged. Undo: worker_on false, the previous image, core_worker_record back to its 25-authority.sql body; the
-- identity, core_worker_id and the three grants may stay (nothing else reads them).
-- from_sql: 8dad0201cb73b70d
-- compat_min: 19
-- core/sql/54-worker-id.sql · schema step 42 (W3): the worker's own identity. One definition, as the operator has one (25-authority.sql
-- L6-L13): the identity at the operator's seed key core:worker, its own creator (core_node_self). It writes the worker's records and
-- nothing else. brain-api turns away a signed statement naming it (server.py caller()), so only its own worker can act as it.
-- Step 42 writes no data (nodata): the identity, its core_worker_id entry and its three grants are made by core_worker_ensure(),
-- which brain-api calls at start (listen.py, worker.py on()); a new brain gets them from bootstrap.sql. Until then core_worker()
-- is NULL and core_worker_record keeps the step-25 condition (the operator), so code from step 41 on runs on step 42 unchanged.
SET ROLE core_owner;

CREATE TABLE core_worker_id (id uuid NOT NULL UNIQUE);

-- what core_worker_id must be, from the seed key alone: the operator's node at key core:worker (core_key_id, 23-own-ids.sql, with the
-- operator as the caller), when that node is an identity (25-authority.sql L16-L19). The caller is put back as it was found.
CREATE FUNCTION core_worker_rebuilt() RETURNS TABLE (id uuid) LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); k uuid;
BEGIN
  IF op IS NULL THEN RETURN; END IF;
  PERFORM set_config('core.caller', op::text, true);
  k := public.core_key_id('core:worker');
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN QUERY SELECT k WHERE EXISTS (SELECT 1 FROM public.core_identity i WHERE i.id = k);
END$$;
CREATE FUNCTION core_worker_diff() RETURNS TABLE (id uuid, what text) LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, 'missing' FROM public.core_worker_rebuilt() r WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_id w WHERE w.id = r.id)
  UNION ALL
  SELECT w.id, 'extra' FROM public.core_worker_id w WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt() r WHERE r.id = w.id)
$$;
-- verify (28-verify.sql runs every core_*check): core_worker_id is the seed key's identity; a brain with an operator has that identity;
-- and the identity is a member of nothing and in nothing (in the operator's group it would vouch as the operator: server.py L1025-L1036)
CREATE FUNCTION core_worker_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_worker_diff())
       + CASE WHEN public.core_operator() IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt()) THEN 1 ELSE 0 END
       + (SELECT count(*) FROM public.link l, public.core_worker_id w WHERE l.src = w.id AND l.kind IN (1, 5))
$$;
-- the repair, and the one writer of core_worker_id: bootstrap.sql, core_worker_ensure and the stands call it. Returns what it changed.
CREATE FUNCTION core_worker_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  LOCK TABLE public.core_worker_id IN EXCLUSIVE MODE;
  WITH d AS (DELETE FROM public.core_worker_id w WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt() r WHERE r.id = w.id) RETURNING 1),
       a AS (INSERT INTO public.core_worker_id (id) SELECT r.id FROM public.core_worker_rebuilt() r ON CONFLICT DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM d) + (SELECT count(*) FROM a)
$$;

CREATE FUNCTION core_worker() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT id FROM public.core_worker_id LIMIT 1
$$;
-- replaces 25-authority.sql L193-L201 in place: worker records are written by the worker's identity alone, never by the operator; on a
-- brain whose identity is not made yet (step 42 before core_worker_ensure ran) the step-25 condition stands: the operator writes them
CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker() OR NOT public.core_may_change(item) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;
-- the worker's identity where it is missing (step 42 writes no data): the node at the operator's key core:worker, made by itself, its
-- core_worker_id entry (core_worker_repair), and, when the node is made here, change on worker:queue, worker:stops and worker:automations
-- by the operator, their creator (a seed of these on a new brain names core:worker itself). No argument and no caller input: any
-- core_app session may call it, and a second call writes nothing. True when it made anything. The caller is put back as it was found.
CREATE FUNCTION core_worker_ensure() RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE op uuid := public.core_operator(); was text := current_setting('core.caller', true); wk uuid; made boolean := false;
BEGIN
  IF op IS NULL THEN RETURN false; END IF;
  LOCK TABLE public.core_worker_id IN EXCLUSIVE MODE;
  wk := public.core_key_id_of(op, 'core:worker');
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = wk) THEN
    PERFORM set_config('core.caller', wk::text, true);
    PERFORM public.core_node_self('{"kind":"Identity","name":"Worker"}');
    PERFORM set_config('core.caller', op::text, true);
    INSERT INTO public.link (src, dst, kind)
      SELECT wk, n.id, 3 FROM public.node n
       WHERE n.id IN (public.core_key_id_of(op, 'worker:queue'), public.core_key_id_of(op, 'worker:stops'), public.core_key_id_of(op, 'worker:automations'));
    made := true;
  END IF;
  PERFORM set_config('core.caller', op::text, true);
  IF public.core_worker_repair() > 0 THEN made := true; END IF;
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN made;
END$$;
REVOKE EXECUTE ON FUNCTION core_worker(), core_worker_ensure() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_worker(), core_worker_ensure() TO core_app;
