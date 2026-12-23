-- core/sql/16-queue.sql · the work queue: claim and done (B4/B5). Built 20 Nov 2026, proven by
-- core/api/stream_test.py. No new table: a queue is a node; a work item is a node `in` it; a lease and a result are facts
-- (source `queue`) on the item, so the change record already holds the whole history.
--   core_claim(queue, seconds): the first item in the queue (id order) that the caller may change, that has no result and no live
--     lease, taken under a row lock on the item (SKIP LOCKED: two workers never wait on or take the same one); writes a lease fact
--     {op: lease, lease: <uuid>, until} stamped by the caller. A lease past its `until` is no lease: the item is claimable again.
--     Since schema step 9 it walks queue_open (core/sql/22-queue-open.sql: the queue's items with no result), not every `in` link,
--     so its cost follows the open items, not the history; the state is still read from the item's facts under the lock.
--   core_done(item, lease, result): under the same lock, only for the item's newest lease, still live, and no result yet;
--     writes {op: done, lease, result}. So an item is done exactly once, and a worker whose lease ran out cannot finish it.
-- NOT BUILT: the run pass (claim answering a pass that writes as the work's owner). Claim and done run as the claiming caller's
-- own identity; the pass waits for identity's design. Known gap: a caller who may change an item can also add a `queue` fact
-- by hand (it could block or fake its own item, never another's).
SET ROLE core_owner;

CREATE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT (f.body->>'lease')::uuid FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         (SELECT (f.body->>'until')::timestamptz FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1),
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;

CREATE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim.queue ORDER BY o.item LOOP   -- open items only (22, A18)
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;                                   -- another worker holds it right now
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

CREATE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  -- a lease is the claimer's alone (step 11, found by an independent run): its id is readable by anyone who sees the item,
  -- so knowing it proves nothing; the lease fact's writer must be the caller
  IF (SELECT f.by FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;
GRANT EXECUTE ON FUNCTION core_claim(uuid, int), core_done(uuid, uuid, jsonb) TO core_app;
