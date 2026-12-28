-- The records the core writes for a caller: a signed act and a confirm. Their bodies are built here from typed values only.
SET ROLE core_owner;

CREATE FUNCTION core_sign_record(act_hash text, act text, n_ops int, relayed_by uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN   -- the record's body is built here from typed values only; no caller-chosen body reaches a core writer
  IF act_hash !~ '^[0-9a-f]{64}$' OR act NOT IN ('batch', 'erase', 'join') OR n_ops IS NULL OR n_ops < 0
     OR (relayed_by IS NOT NULL AND NOT public.core_may_see(relayed_by)) THEN
    RAISE EXCEPTION 'a signed act is a sha256 in hex, batch, erase or join, a count, and the record of who relayed it' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (public.core_caller(),
    jsonb_build_object('op', 'signed-act', 'hash', act_hash, 'act', act, 'ops', n_ops, 'result', 'done', 'relayed_by', relayed_by), 'sign')
  RETURNING id INTO r;
  RETURN r;
END$$;

CREATE FUNCTION core_confirm_record(node uuid, choice text, request_rev int, approves_node uuid, approves_rev int, approves_sha256 text,
  type_node uuid, type_rev int) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint; via text := current_setting('core.via', true); me uuid := public.core_caller();
BEGIN
  IF via IS DISTINCT FROM 'confirm' THEN
    RAISE EXCEPTION 'a confirm comes only from the confirm door' USING ERRCODE = '42501';
  END IF;
  IF me IS NULL OR node IS NULL OR NOT public.core_may_change(node) THEN
    RAISE EXCEPTION 'may not confirm on this node' USING ERRCODE = '42501';
  END IF;
  IF choice IS NULL OR length(choice) NOT BETWEEN 1 AND 40 OR choice ~ '[[:cntrl:]]' OR request_rev IS NULL OR request_rev < 1
     OR (approves_sha256 IS NOT NULL AND approves_sha256 !~ '^[0-9a-f]{64}$')
     OR ((approves_node IS NULL) <> (approves_rev IS NULL) OR (approves_node IS NULL) <> (approves_sha256 IS NULL))
     OR (approves_rev IS NOT NULL AND approves_rev < 1) OR type_node IS NULL OR type_rev IS NULL OR type_rev < 1 THEN
    RAISE EXCEPTION 'a confirm names a choice, the revision read and, if any, what it approves' USING ERRCODE = '22023';
  END IF;
  -- the closing edit: this node is now at request_rev + 1, and that edit was made in this transaction by this caller
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = core_confirm_record.node AND n.rev = request_rev + 1)
     OR NOT EXISTS (SELECT 1 FROM public.node_rev v WHERE v.node = core_confirm_record.node AND v.rev = request_rev + 1
                     AND v.tx = pg_current_xact_id() AND v.by = me) THEN
    RAISE EXCEPTION 'a confirm goes with its own edit of the node, in the same act' USING ERRCODE = '42501';
  END IF;
  -- what it approves and the Type that said what an answer is: exactly as they stand now, in this act
  IF approves_node IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = approves_node AND n.rev = approves_rev
       AND public.core_may_see(n.id) AND encode(sha256(convert_to(n.body, 'UTF8')), 'hex') = approves_sha256) THEN
    RAISE EXCEPTION 'what it approves is not at the revision and bytes that were confirmed' USING ERRCODE = '42501';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = type_node AND n.rev = type_rev AND public.core_may_see(n.id)) THEN
    RAISE EXCEPTION 'the answer''s definition is not at the revision that was read' USING ERRCODE = '42501';
  END IF;
  -- one confirm per act: the index fact_confirm_once refuses a second (records/tables.sql), answered 409
  INSERT INTO public.fact (node, body, source) VALUES (core_confirm_record.node,
    jsonb_build_object('op', 'confirm', 'choice', choice, 'request_rev', request_rev, 'approves_node', approves_node,
                       'approves_rev', approves_rev, 'approves_sha256', approves_sha256, 'type_node', type_node, 'type_rev', type_rev,
                       'via', via), 'confirm')
  RETURNING id INTO r;
  RETURN r;
END$$;

GRANT EXECUTE ON FUNCTION core_sign_record(text, text, int, uuid), core_confirm_record(uuid, text, int, uuid, int, text, uuid, int) TO core_app;
