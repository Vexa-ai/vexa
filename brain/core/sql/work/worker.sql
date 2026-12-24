-- The worker's own identity: it writes the worker's records and nothing else. The identity is the node at the operator's key
-- core:worker. The API makes it at its first start (core_worker_ensure) and refuses a signed statement that names it.
SET ROLE core_owner;

CREATE TABLE core_worker_id (id uuid NOT NULL UNIQUE);
CREATE FUNCTION core_worker() RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT id FROM public.core_worker_id LIMIT 1
$$;

-- Makes the worker's identity where it is missing: the node at the operator's key core:worker, made by itself, its core_worker_id entry,
-- and, when the node is made here, change on worker:queue, worker:stops and worker:automations, given by the operator. It takes no
-- argument and writes nothing the second time, so any session of the API may call it. True when it made anything. The caller is put back
-- as it was found.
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

-- The worker's records. They need change on the item, or an automation carried by a live setup landed on "all". Until the identity
-- exists, the operator writes them.
CREATE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst AND d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                              WHERE l.src = item AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r;
  RETURN r;
END$$;

-- ---- Upkeep
-- What core_worker_id must be, from the key alone: the operator's node at the key core:worker, when that node is an identity. The caller is
-- put back as it was found.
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

-- core_worker_id is the key's identity, and that identity is a member of nothing and filed in nothing: in the operator's group it would
-- hold the operator's rights. No identity yet is no fault: the worker makes its own at its first start.
CREATE FUNCTION core_worker_check() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT count(*) FROM public.core_worker_diff())
       + (SELECT count(*) FROM public.link l, public.core_worker_id w WHERE l.src = w.id AND l.kind IN (1, 5))
$$;

-- The repair, and the one writer of core_worker_id. Returns what it changed.
CREATE FUNCTION core_worker_repair() RETURNS bigint LANGUAGE sql SET search_path = pg_catalog, pg_temp AS $$
  LOCK TABLE public.core_worker_id IN EXCLUSIVE MODE;
  WITH d AS (DELETE FROM public.core_worker_id w WHERE NOT EXISTS (SELECT 1 FROM public.core_worker_rebuilt() r WHERE r.id = w.id) RETURNING 1),
       a AS (INSERT INTO public.core_worker_id (id) SELECT r.id FROM public.core_worker_rebuilt() r ON CONFLICT DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM d) + (SELECT count(*) FROM a)
$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_worker(), core_worker_ensure(), core_worker_record(uuid, jsonb) TO core_app;
