-- core/sql/13-erase.sql · erase: the one door through append-only (operation 4; B6, B7).
-- Not a spike-proven mechanism yet: built 20 Nov 2026 for brain-api's `erase` call, proven by core/api/doors_test.py.
--
-- What it erases (the caller erases THEMSELVES; any other "who may erase whom" is open):
--   * the caller's own content: every node the caller alone holds a lasting `change` on, that is not `in` any collection
--     (a node others co-own, or one filed into a shared collection, is shared content and survives: OPEN, redaction);
--   * every fact on those nodes and on the caller's own node, the change record included (the record of an edit carries the
--     previous body, so it IS content);
--   * every fact the caller wrote anywhere else that is not the change record;
--   * every link touching those nodes or the caller (memberships, grants held or given), and their derived rows
--     (closure, cgrant, search_idx, meter) through the usual triggers plus an explicit sweep.
-- What it keeps:
--   * the caller's node, as a tombstone with body {"kind":"Erased"} and only its own lasting change link: the person's id is the
--     key of "who did what", so the change record of the caller's acts on OTHER people's nodes survives, stamped `by` that id;
--   * a receipt: one fact (source `erase`) on the tombstone with the act's hash, the counts, and every act by OTHERS on the
--     erased nodes (by, op, kind, at) without their content.
-- OPEN: text the caller wrote into others' nodes (current bodies, and `prev` bodies in others' records) is not redacted.
-- Cost: it takes ACCESS EXCLUSIVE on fact and link for the act (the append-only trigger is lifted for this transaction only).
SET ROLE core_owner;

CREATE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '«all» cannot be erased' USING ERRCODE = '42501'; END IF;
  -- locks first (taking them after reads could deadlock with another erase)
  LOCK TABLE public.link, public.fact IN ACCESS EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  SELECT coalesce(array_agg(DISTINCT l.dst), '{}') INTO t FROM public.link l
   WHERE l.kind = 3 AND l.src = me AND l.until IS NULL AND l.dst <> me
     AND l.dst <> '00000000-0000-0000-0000-000000000001'::uuid
     AND NOT EXISTS (SELECT 1 FROM public.link o WHERE o.dst = l.dst AND o.kind = 3 AND o.src <> me)
     AND NOT EXISTS (SELECT 1 FROM public.closure c WHERE c.node = l.dst AND c.kind = 5);
  nn := cardinality(t);

  -- the receipt's audit part: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM public.fact f WHERE (f.node = ANY (t) OR f.node = me) AND f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;

  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node holds no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  DELETE FROM public.fact WHERE by = me AND source <> 'core' AND left(source, 5) <> 'core:';
  GET DIAGNOSTICS nf2 = ROW_COUNT;
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.node WHERE id = ANY (t);

  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  RETURN r;
END$$;
GRANT EXECUTE ON FUNCTION core_erase_self(text) TO core_app;
