-- What a person said with their own hand, kept for good: an act signed with their own key, and an answer on the confirm page. Each stands in the same write as what it
-- lets happen, so either both are there or neither.
SET ROLE core_owner;

-- * This act was signed by the caller. content: {"hash", "act": "write" or "erase", "ops": how many, "relayed_by": who brought it, or null}. 23505: that very text was
-- used before. Its hash is remembered longer than a signature holds (passes.sql).
CREATE FUNCTION core_note_signed(content jsonb, signer uuid) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE good boolean := false; said bigint;
BEGIN
  IF signer IS DISTINCT FROM (public.core_acting()).account THEN PERFORM public.core_refuse(NULL); END IF;
  IF public.core_comes_by('erase') <> 'yes' THEN PERFORM public.core_refuse(public.core_themselves(signer)); END IF;
  IF jsonb_typeof(content) = 'object' THEN
    good := content ?& '{hash,act,ops,relayed_by}' AND content - '{hash,act,ops,relayed_by}'::text[] = '{}' AND content->>'hash' ~ '^[0-9a-f]{64}$'
        AND content->>'act' IN ('write', 'erase') AND jsonb_typeof(content->'ops') = 'number' AND content->>'ops' ~ '^[0-9]{1,6}$'
        AND (jsonb_typeof(content->'relayed_by') = 'null' OR public.core_is_account(public.core_id_of_text(content->>'relayed_by')));
  END IF;
  IF good IS NOT TRUE THEN RAISE EXCEPTION 'what was signed: its hash, write or erase, how many operations, and who brought it' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.pass (key, until) VALUES (content->>'hash', public.core_longest_kept()) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN RAISE EXCEPTION 'this was done by this signature already' USING ERRCODE = '23505'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (signer, content || '{"op": "signed-act", "result": "done"}', 'sign') RETURNING id INTO said;
  RETURN said;
END$$;

-- * The caller answered what waited for their yes, on the confirm page, the one place no page of a Package draws. answer: {"choice": "yes" or "no", "approves":
-- {"node", "rev", "hash"}}: the very text they were shown. When it is another by now, they said yes to something else, and nothing happens.
CREATE FUNCTION core_note_confirmed(node uuid, rev integer, answer jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant public.core_acting := public.core_acting(); asked constant uuid := node; its public.node; said bigint; late text;
BEGIN
  PERFORM public.core_refuse(public.core_comes_by('confirm'));
  SELECT n.* INTO its FROM public.node n WHERE n.id = asked AND n.kind = 'Waiting' AND public.core_is_theirs(n.id, me.account) FOR NO KEY UPDATE;       -- of two answers the first counts
  IF NOT FOUND THEN PERFORM public.core_refuse(NULL); END IF;
  IF EXISTS (SELECT 1 FROM public.fact f WHERE f.node = asked AND f.source = 'confirm') THEN RAISE EXCEPTION 'this was answered already' USING ERRCODE = '23505'; END IF;
  late := public.core_json(its.body)->>'until';
  IF its.ended IS NOT NULL OR (CASE WHEN pg_input_is_valid(late, 'timestamptz') THEN late::timestamptz <= now() ELSE true END) THEN
    RAISE EXCEPTION 'it is too late for this one' USING ERRCODE = '23514'; END IF;
  IF (answer->>'choice' IN ('yes', 'no') AND answer - '{choice,approves}'::text[] = '{}' AND rev = its.rev
      AND answer->'approves' = jsonb_build_object('node', asked, 'rev', its.rev, 'hash', encode(sha256(convert_to(its.body, 'UTF8')), 'hex'))) IS NOT TRUE THEN
    RAISE EXCEPTION 'yes or no, to the very text that waits now' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.fact (node, body, source) VALUES (asked, answer || jsonb_build_object('op', 'confirm', 'rev', its.rev), 'confirm') RETURNING id INTO said;
  RETURN said;
END$$;
