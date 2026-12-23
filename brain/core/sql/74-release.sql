-- core/sql/74-release.sql · core_release (step 75, 15 Dec 2026): the claimer gives back an item it claimed and has not started.
-- Why: the worker claims an item with a lease of an hour (S4: longer than the longest run), and hands an item whose trigger node a
-- runner already holds to that runner to run next (queue-first, HELD_MAX). A process that stops (a roll, a restart) used to leave every
-- item handed and not started to its lease, so a roll stranded them for up to an hour. Now it gives each back: the item is claimable at
-- once, by any worker. An item a runner has begun is not given back; its run ends or its lease runs out, as before.
-- How: the lease is the newest 'lease' fact of source queue (core_queue_state). Giving it back writes one more lease fact with the same
-- lease id and an until of now, so the item's live lease has run out: core_claim takes it on its next call (until > now() is false),
-- core_done refuses the given-back lease (until <= clock_timestamp()). No other function changes; no row is rewritten.
-- Only the claimer gives back its own live lease, as core_done checks it (step 11): the caller may change the item, the item is not
-- done, the lease named is the item's newest, still live, and its fact's writer is the caller. Anything else answers false and writes
-- nothing (stopping is best effort: a lease that ran out or was taken again is no longer the caller's to give).
SET ROLE core_owner;

CREATE FUNCTION core_release(item uuid, lease uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done OR st.lease IS DISTINCT FROM core_release.lease OR st.until <= clock_timestamp() THEN RETURN false; END IF;
  IF (SELECT f.by FROM public.fact f WHERE f.node = core_release.item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
     IS DISTINCT FROM public.core_caller() THEN RETURN false; END IF;
  INSERT INTO public.fact (node, body, source)
  VALUES (core_release.item, jsonb_build_object('op', 'lease', 'lease', core_release.lease, 'until', clock_timestamp(), 'released', true), 'queue');
  RETURN true;
END$$;
REVOKE EXECUTE ON FUNCTION core_release(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_release(uuid, uuid) TO core_app;
