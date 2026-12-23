-- core/sql/49-request.sql · schema step 37: a write applies once per request id (C3a), and a refusal can name an ended
-- grant (access B1). The receipt is a core record on the caller's node, {kind: receipt, request, ops: sha256 of what was sent,
-- answer}, kept once by fact_once (30-cause.sql) and read only by who may change that node (core_fact_change_only).
SET ROLE core_owner;

-- the caller's own receipt for this request id, {ops, answer}, or NULL; the probe is fact_once's own expression
CREATE FUNCTION core_receipt_of(rid text) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.body - 'kind' - 'request' FROM public.fact f
   WHERE f.node = public.core_caller() AND f.by = public.core_caller() AND f.source = 'core' AND f.body->>'kind' = 'receipt'
     AND (CASE f.body->>'kind' WHEN 'hook' THEN f.body->>'event_id' ELSE f.body->>'request' END) = rid
$$;
REVOKE ALL ON FUNCTION core_receipt_of(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_receipt_of(text) TO core_app;

-- the receipt, written last in the write's own transaction. Source core, so only this function writes one: it runs as core_rec, as
-- node_rec does (the hand-over below). A twin that committed first has the index entry: 23505 on fact_once rolls this whole write
-- back, and the API answers the twin's receipt.
CREATE FUNCTION core_receipt(rid text, ops text, answer jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF rid IS NULL OR rid !~ '^[A-Za-z0-9._:-]{8,128}$' OR ops IS NULL OR ops !~ '^[0-9a-f]{64}$' OR jsonb_typeof(answer) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'a receipt names a request id, the hash of what was sent and the answer' USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.fact (node, body, source)
    VALUES (public.core_caller(), jsonb_build_object('kind', 'receipt', 'request', rid, 'ops', ops, 'answer', answer), 'core');
END$$;
REVOKE ALL ON FUNCTION core_receipt(text, text, jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_receipt(text, text, jsonb) TO core_app;

-- when the caller's change on x ended, else NULL (access B1). Seen and not changed: the latest past end of a change grant from the
-- caller's side (itself, its groups, "all") on x or a collection x is in, or the latest removal of the caller's own member link to
-- a group that still has a live change grant there (link_rec's link.remove half on the caller's node, paired by lid with the
-- group's half, 07-record.sql). Not seen: only the caller's own see or change grants there whose end has passed, links link_see
-- already shows it (08-walls.sql, case b), so it says nothing a 404 hides.
CREATE FUNCTION core_grant_ended(x uuid) RETURNS timestamptz LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); xs uuid[];
BEGIN
  IF x IS NULL OR public.core_may_change(x) THEN RETURN NULL; END IF;
  xs := ARRAY[x] || ARRAY(SELECT c.anc FROM public.closure c WHERE c.node = x AND c.kind = 5);
  IF NOT public.core_may_see(x) THEN
    RETURN (SELECT max(a.until) FROM public.link a WHERE a.dst = ANY (xs) AND a.kind IN (2, 3) AND a.src = me AND a.until <= now());
  END IF;
  RETURN GREATEST(
    (SELECT max(a.until) FROM public.link a
      WHERE a.dst = ANY (xs) AND a.kind = 3 AND a.src = ANY (public.core_groups()) AND a.until <= now()),
    (SELECT max(m.at) FROM public.fact m
      WHERE m.node = me AND m.source = 'core' AND m.body->>'op' = 'link.remove' AND m.body->>'side' = 'src' AND m.body->>'kind' = '1'
        AND EXISTS (SELECT 1 FROM public.link g, public.fact h
                     WHERE g.dst = ANY (xs) AND g.kind = 3 AND (g.until IS NULL OR g.until > now()) AND NOT g.src = ANY (public.core_groups())
                       AND h.node = g.src AND h.source = 'core' AND h.body->>'op' = 'link.remove' AND h.body->>'side' = 'dst'
                       AND h.body->>'kind' = '1' AND h.body->>'lid' = m.body->>'lid')));
END$$;
REVOKE ALL ON FUNCTION core_grant_ended(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_grant_ended(uuid) TO core_app;

-- core_receipt runs as core_rec, not as the owner: the hand-over of 07-record.sql, for this one function
RESET ROLE;
BEGIN;
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_receipt(text, text, jsonb) OWNER TO core_rec;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
COMMIT;
