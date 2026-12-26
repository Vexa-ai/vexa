-- deploy/migrations/75.sql · step 74 -> 75 (core/sql/74-release.sql, 15 Dec 2026): core_release, the claimer gives back an item it
-- claimed and has not started, **NODATA**. One new function (SECURITY DEFINER, EXECUTE to core_app only); no table, column, index,
-- trigger or row; no other function changes. Why: the worker claims with a lease of an hour and hands an item whose trigger node a
-- runner holds to that runner (queue-first); a process that stopped left every handed, unstarted item to its lease, so a roll stranded
-- them for up to an hour. Giving one back writes one lease fact with the same lease id and until = now: core_claim takes the item on its
-- next call, core_done refuses that lease. Only the claimer's own live lease on an item not done; anything else answers false and writes
-- nothing. compat_min 56: code of steps 56-74 never calls it. Undo: DROP FUNCTION core_release(uuid, uuid). The parked data step (the
-- order index's one fill) moves to 76. core/tests/98_release.py.
-- from_sql: de52e5b9c65aa9bf
-- compat_min: 56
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
