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
  IF public.core_worker_id_check() > 0 THEN PERFORM public.core_worker_id_rebuild(); made := true; END IF;   -- the register's one way
  PERFORM set_config('core.caller', coalesce(was, ''), true);
  RETURN made;
END$$;

-- The worker's records. What a run says is kept with the runs (work/runs.sql), the rest are facts. They need change on the item, a run
-- of its own, or an automation carried by a live setup landed on "all", or one that a group's own package carries there. Until the
-- identity exists, the operator writes them, all as facts.
CREATE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item) OR EXISTS (SELECT 1 FROM public.run x WHERE x.id = item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst
                              WHERE l.src = item AND l.kind = 5 AND (l.until IS NULL OR l.until > now()) AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
                                AND (d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                                     OR EXISTS (SELECT 1 FROM public.core_place p JOIN public.core_creator c ON c.node = item AND c.holder = p.keeper WHERE p.id = d.scope))))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  IF public.core_worker() IS NOT NULL THEN r := public.core_run_said(item, body); END IF;     -- of a run: work/runs.sql
  IF r IS NULL THEN INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r; END IF;
  RETURN r;
END$$;

-- ---- The automations of groups
-- Why an automation with this body does not run when a group's own package brings it; NULL: it runs. A group's package is written by the person who made
-- the group, not by the operator: its automation works on that group's records and goes outside only for a person who agreed to it.
CREATE FUNCTION core_not_at_a_group(b jsonb) RETURNS text LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE t jsonb; st jsonb;
BEGIN
  FOR t IN SELECT x FROM jsonb_array_elements(CASE jsonb_typeof(b->'trigger') WHEN 'array' THEN b->'trigger' ELSE jsonb_build_array(coalesce(b->'trigger', '{}')) END) x LOOP
    IF t->>'fact_kind' = 'hook' THEN RETURN 'a service sets it off: what services send is heard for everyone, not for one group'; END IF;
    IF t ? 'grant' OR t->'for_each' ? 'grant' THEN RETURN 'it goes through the records of everybody who agreed, not through one group''s'; END IF;
    IF (t ? 'on' OR t ? 'for_each') AND jsonb_typeof(b->'scope') IS DISTINCT FROM 'string' THEN
      RETURN 'its scope is no collection of the group'; END IF;
  END LOOP;
  FOR st IN SELECT x FROM jsonb_path_query(b, 'strict $.** ? (@.type() == "object" && exists (@.action))', silent => true) x LOOP
    IF st->>'action' IN ('snapshot', 'put_copies') THEN RETURN 'it copies sealed records'; END IF;
    IF st->>'action' IN ('fetch_url', 'keep_file_from') THEN RETURN 'it reads the open web'; END IF;
    IF st->>'action' IN ('request', 'agent') AND coalesce(st->>'as', 'self') IN ('self', b->>'run_as') THEN RETURN 'it calls a service for nobody: at a group a person agrees to it first'; END IF;
  END LOOP;
  RETURN NULL;
END$$;

-- who is the identity that `hand` made for automation a: at the key automation-identity:<a>, or at that of another automation, whose identity names a
-- among those it is shared with. The worker reads as run_as before a run is judged, to list records and to follow changes, so this is asked before.
CREATE FUNCTION core_automation_acts_as(hand uuid, a uuid, who text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n JOIN public.core_creator c ON c.node = n.id AND c.holder = hand CROSS JOIN LATERAL public.b2_json(n.body) b
                  WHERE n.id = CASE WHEN pg_input_is_valid(who, 'uuid') THEN who::uuid END AND n.by = hand AND b->>'kind' = 'Identity' AND public.core_ended_at(n.id) IS NULL
                    AND (n.id = public.core_key_id_of(hand, 'automation-identity:' || a)
                         OR (b->'shared' ? a::text AND n.id = public.core_key_id_of(hand, 'automation-identity:' || (b->>'automation'))))) $$;

-- The automations in force at groups, for the worker alone, or the one asked for: written by the hand of its place (the keeper), listed by a live setup of
-- that place, neither it nor the place ended. scope: where it works, the place's own box when its collection is one that every place keeps for itself.
CREATE FUNCTION core_group_automations(one uuid DEFAULT NULL) RETURNS TABLE (id uuid, rev int, by uuid, at timestamptz, body text, place uuid, hand uuid, scope text, why text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads these' USING ERRCODE = '42501'; END IF;
  RETURN QUERY
    SELECT DISTINCT ON (n.id) n.id, n.rev, n.by, n.at, n.body, p.id, p.keeper,
           CASE WHEN o.sc IS NOT NULL AND public.core_kept_apart(o.sc) THEN (SELECT x.box::text FROM public.core_boxes x WHERE x.of = o.sc AND x.place = p.id) ELSE o.b->>'scope' END,
           CASE WHEN public.core_automation_acts_as(p.keeper, n.id, o.b->>'run_as') THEN public.core_not_at_a_group(o.b) ELSE 'it acts as somebody else: its identity was not made for it' END
      FROM public.core_place p JOIN public.landed d ON d.scope = p.id JOIN public.node s ON s.id = d.setup JOIN public.link l ON l.dst = d.setup AND l.kind = 5 AND l.until IS NULL
      JOIN public.node n ON n.id = l.src JOIN public.core_creator c ON c.node = n.id AND c.holder = p.keeper
      CROSS JOIN LATERAL (SELECT public.b2_json(n.body) AS b, public.b2_json(s.body)->'holds' AS holds) j
      CROSS JOIN LATERAL (SELECT j.b, CASE WHEN pg_input_is_valid(j.b->>'scope', 'uuid') THEN (j.b->>'scope')::uuid END AS sc) o
     WHERE (one IS NULL OR n.id = one) AND n.by = p.keeper AND s.by = p.keeper AND o.b->>'kind' = 'Automation' AND (j.holds ? (o.b->>'run_as') OR j.holds ? n.id::text)
       AND public.core_ended_at(p.id) IS NULL AND public.core_ended_at(d.setup) IS NULL AND public.core_ended_at(n.id) IS NULL
     ORDER BY n.id;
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

-- The pair of the register (operating/made.sql): core_worker_id made again from the operator's key, and how many rows differ from it.
CREATE FUNCTION core_worker_id_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  DELETE FROM public.core_worker_id;
  INSERT INTO public.core_worker_id (id) SELECT r.id FROM public.core_worker_rebuilt() r;
  GET DIAGNOSTICS n = ROW_COUNT; RETURN n;
END$$;
CREATE FUNCTION core_worker_id_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_worker_diff()
$$;

-- ---- Who may do the Brain's own work: the one place that names it. Each answers the caller, or refuses (42501).
--   the worker      queues, takes and ends runs, and keeps what it says of records
--   a keeper        the worker or an operator: lets go of what is past its term
--   an operator     settles a failed run
-- Reading runs is a keeper's: core_work_keeps() is false for anyone else, whose reads find nothing.
CREATE FUNCTION core_run_worker() RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF me IS NULL OR me IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'runs are the worker''s' USING ERRCODE = '42501'; END IF;
  RETURN me;
END$$;

CREATE FUNCTION core_work_keeps() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.core_caller() = public.core_worker() OR public.core_is_operator(public.core_caller()), false)
$$;

CREATE FUNCTION core_work_keeper(what text) RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT public.core_work_keeps() THEN RAISE EXCEPTION '% are let go by the worker or an operator', what USING ERRCODE = '42501'; END IF;
  RETURN public.core_caller();
END$$;

CREATE FUNCTION core_work_operator() RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF me IS NULL OR NOT public.core_is_operator(me) THEN RAISE EXCEPTION 'a failed run is settled by an operator' USING ERRCODE = '42501'; END IF;
  RETURN me;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_worker(), core_worker_ensure(), core_worker_record(uuid, jsonb), core_group_automations(uuid) TO core_app;
