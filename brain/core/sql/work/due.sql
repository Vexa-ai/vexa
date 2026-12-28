-- When a schedule is due, kept as a row, and the few keyed reads the worker needs so that no work is lost for an answer cut short.
--   run_due   one row for each automation with a schedule: the schedule as it stands, since when it stands so, and the newest slot
--             queued. An install that writes the automation again without changing its schedule does not touch it, so a slot that came
--             before the install is still the schedule's own
SET ROLE core_owner;

CREATE TABLE run_due (
  automation uuid PRIMARY KEY,
  schedule   jsonb NOT NULL,                              -- every, or daily with its zone and days: core_run_schedule
  since      timestamptz NOT NULL,                        -- the revision that gave the schedule this form
  slot       bigint,                                      -- the newest slot queued, none yet
  at         timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE run_due ENABLE ROW LEVEL SECURITY;            -- no policy: only the owner's functions read it
ALTER TABLE run_due FORCE ROW LEVEL SECURITY;

-- The part of a trigger that says when: NULL for one that is not a schedule. A list of triggers holds at most one schedule.
CREATE FUNCTION core_run_schedule(t jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT (SELECT jsonb_object_agg(k.key, k.value) FROM jsonb_each(s.t) k WHERE k.key IN ('every', 'daily', 'zone', 'days'))
    FROM (SELECT x AS t FROM jsonb_array_elements(CASE WHEN jsonb_typeof(t) = 'array' THEN t ELSE jsonb_build_array(t) END) x
           WHERE jsonb_typeof(x) = 'object' AND (x ? 'every' OR x ? 'daily') LIMIT 1) s
$$;

-- The schedule's row, made or changed: since moves only when the schedule itself changed, to `made`, the revision that changed it.
CREATE FUNCTION core_run_due(automation uuid, schedule jsonb, made timestamptz) RETURNS TABLE (since timestamptz, slot bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  PERFORM public.core_run_worker();
  INSERT INTO public.run_due AS d (automation, schedule, since) VALUES (core_run_due.automation, core_run_due.schedule, core_run_due.made)
  ON CONFLICT (automation) DO UPDATE SET schedule = EXCLUDED.schedule, since = EXCLUDED.since, slot = NULL, at = now()
   WHERE d.schedule IS DISTINCT FROM EXCLUDED.schedule;
  RETURN QUERY SELECT d.since, d.slot FROM public.run_due d WHERE d.automation = core_run_due.automation;
END$$;

-- A slot was queued: the row keeps the newest.
CREATE FUNCTION core_run_due_queued(automation uuid, slot bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_worker();
  UPDATE public.run_due d SET slot = greatest(d.slot, core_run_due_queued.slot), at = now() WHERE d.automation = core_run_due_queued.automation;
END$$;

-- run_due is what the worker found of each schedule and the newest slot it queued. Nothing else holds that slot, so run_due is no made
-- table: it is carried as it stands, and an empty one would queue a slot a second time. The check counts the rows whose automation is
-- gone or whose schedule is another now; the report and the carry ask it.
CREATE FUNCTION core_run_due_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.run_due d LEFT JOIN public.node n ON n.id = d.automation
   WHERE n.id IS NULL OR public.core_run_schedule(public.b2_json(n.body)->'trigger') IS DISTINCT FROM d.schedule
$$;

-- What the worker said about a node under one slot of run_kept (core_run_slot), by its key, however many others it said since.
CREATE FUNCTION core_run_kept_at(node uuid, slot text) RETURNS TABLE (id bigint, body jsonb, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_worker();
  RETURN QUERY SELECT k.id, k.body, k.by, k.at FROM public.run_kept k WHERE k.node = core_run_kept_at.node AND k.slot = core_run_kept_at.slot;
END$$;

-- Whether the node has a fact, of one of the kinds when they are given, that came after the event and in another transaction: what was
-- written with the event in one transaction is part of it, not newer. A transaction's facts share its time (`at` is now(), the
-- transaction's start), so another time is another transaction. Read as the caller, who sees what they may.
CREATE FUNCTION core_run_newer(node uuid, event bigint, kinds text[]) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f
                  WHERE f.node = core_run_newer.node AND f.id > core_run_newer.event AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                    AND f.at IS DISTINCT FROM (SELECT e.at FROM public.fact e WHERE e.node = core_run_newer.node AND e.id = core_run_newer.event))
$$;

GRANT EXECUTE ON FUNCTION core_run_due(uuid, jsonb, timestamptz), core_run_due_queued(uuid, bigint),
  core_run_kept_at(uuid, text), core_run_newer(uuid, bigint, text[]) TO core_app;
