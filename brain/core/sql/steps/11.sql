-- deploy/migrations/11.sql · step 10 -> 11: a lease is the claimer's alone. core_done refuses a lease the caller did not take
-- (the lease fact's writer must be the caller); found by an independent run (another holder of change finished an item
-- with a lease id read from the item's facts). Same signature, compat_min 1.
-- from_sql: e8e47d87a1941d94
-- compat_min: 1
SET ROLE core_owner;
CREATE OR REPLACE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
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
