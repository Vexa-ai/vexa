-- deploy/migrations/37.sql · step 36 -> 37 (core/sql/30-cause.sql, 49-request.sql and node_edit): a write applies once per request id.
-- fact_once replaces fact_hook_once (one hook per node, event id and writer, as before; one receipt per caller and request
-- id); node_edit's stale RAISE names its constraint (node_rev); three functions for core_app. Additive (compat_min 19): code of step
-- 19 on sends no request id, a hook sent again is still 23505 and a stale edit still 23514 with the same text. No data moves.
-- Undo: build fact_hook_once again, drop fact_once and the three functions.
-- from_sql: 5990fd334756d102
-- compat_min: 19
SET ROLE core_owner;

-- the new index first, then the old one goes. On the 30 Nov copy the scan that builds it read 268,279 facts in 386 ms.
CREATE UNIQUE INDEX fact_once ON fact (node, (body->>'kind'), (CASE body->>'kind' WHEN 'hook' THEN body->>'event_id' ELSE body->>'request' END), by)
  WHERE (body->>'kind' = 'hook' AND left(source, 7) = 'broker:') OR (body->>'kind' = 'receipt' AND source = 'core');
DROP INDEX fact_hook_once;

CREATE OR REPLACE FUNCTION node_edit() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NEW.id <> OLD.id THEN RAISE EXCEPTION 'a node''s id cannot change' USING ERRCODE = '23514'; END IF;
  IF NOT public.core_may_change(OLD.id) THEN
    RAISE EXCEPTION 'caller % may not change node %', public.core_caller(), OLD.id USING ERRCODE = '42501';
  END IF;
  IF NEW.rev <> OLD.rev + 1 THEN     -- also catches an edit that states no revision (NEW.rev = OLD.rev)
    RAISE EXCEPTION 'stale edit: it expects revision %, the current one is % (an edit must SET rev = expected + 1)', NEW.rev - 1, OLD.rev
      USING ERRCODE = '23514', CONSTRAINT = 'node_rev';         -- the API answers it as stale_revision (C3a)
  END IF;
  NEW.by := public.core_caller(); NEW.at := now();
  RETURN NEW;
END$$;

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
GRANT core_rec TO core_owner WITH SET TRUE, INHERIT FALSE;
SET LOCAL ROLE core_owner;
GRANT CREATE ON SCHEMA public TO core_rec;
ALTER FUNCTION core_receipt(text, text, jsonb) OWNER TO core_rec;
REVOKE CREATE ON SCHEMA public FROM core_rec;
RESET ROLE;
REVOKE core_rec FROM core_owner;
