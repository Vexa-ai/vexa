-- When a schedule is due, kept as a row, and the few keyed reads the worker needs so that no work is lost for an answer cut short.
--   run_due   one row for each automation with a schedule: the schedule as it stands, since when it stands so, and the newest slot
--             queued. An install that writes the automation again without changing its schedule does not touch it, so a slot that came
--             before the install is still the schedule's own
--   run_stream one row: the server the change stream was last read on, and, when it was read on another before (a brain restored from a
--             copy), the facts of that one whose transaction numbers this server has not reached yet. The stream never gives them: they
--             are history, and would come back as news once this server's own numbers climb to theirs
-- The worker fills run_due beside its work, a batch at a time (core_run_due_fill_more); until a row is there, the worker makes it itself.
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

-- The fill: the next lim automations by id after its place; those of them that have a schedule and no row get one, since their current
-- revision. A page with none to write is not the end: the fill ends past the last automation. How many it made; NULL once done.
CREATE FUNCTION core_run_due_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int; after uuid; last uuid;
BEGIN
  IF NOT public.core_fill_may(held => false) THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  PERFORM public.core_run_worker();
  IF EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'run_due_filled') THEN RETURN NULL; END IF;
  IF coalesce(lim, 0) < 1 THEN RETURN 0; END IF;
  SELECT (s.value->>'after')::uuid INTO after FROM public.core_setting s WHERE s.key = 'run_due_fill';
  WITH page AS MATERIALIZED (
    SELECT h.node FROM public.node_head h WHERE h.kind = 'Automation' AND (after IS NULL OR h.node > after) ORDER BY h.node LIMIT least(lim, 1000)),
  made AS (
    INSERT INTO public.run_due (automation, schedule, since)
    SELECT x.id, x.s, x.at FROM (
      SELECT n.id, n.at, public.core_run_schedule(public.b2_json(n.body)->'trigger') AS s
        FROM page p JOIN public.node n ON n.id = p.node WHERE NOT EXISTS (SELECT 1 FROM public.run_due d WHERE d.automation = p.node)) x
     WHERE x.s IS NOT NULL
    ON CONFLICT (automation) DO NOTHING RETURNING 1)
  SELECT (SELECT count(*) FROM made), (SELECT p.node FROM page p ORDER BY p.node DESC LIMIT 1) INTO n, last;
  IF last IS NULL THEN
    DELETE FROM public.core_setting WHERE key = 'run_due_fill';
    INSERT INTO public.core_setting (key, value) VALUES ('run_due_filled', 'true') ON CONFLICT (key) DO NOTHING;
    RETURN NULL;
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES ('run_due_fill', jsonb_build_object('after', last))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  RETURN n;
END$$;

-- What the worker said about a node under one slot of run_kept (core_run_slot), by its key, however many others it said since.
CREATE FUNCTION core_run_kept_at(node uuid, slot text) RETURNS TABLE (id bigint, body jsonb, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_worker();
  RETURN QUERY SELECT k.id, k.body, k.by, k.at FROM public.run_kept k WHERE k.node = core_run_kept_at.node AND k.slot = core_run_kept_at.slot;
END$$;

-- Whether the node has a fact, of one of the kinds when they are given, that came after the event and in another transaction: what was
-- written with the event in one transaction is part of it, not newer. Read as the caller, who sees what they may.
CREATE FUNCTION core_run_newer(node uuid, event bigint, kinds text[]) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f
                  WHERE f.node = core_run_newer.node AND f.id > core_run_newer.event AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                    AND f.tx IS DISTINCT FROM (SELECT e.tx FROM public.fact e WHERE e.node = core_run_newer.node AND e.id = core_run_newer.event))
$$;

-- ---- A brain restored onto another server
CREATE TABLE run_stream (
  one      boolean PRIMARY KEY DEFAULT true CHECK (one),
  server   numeric,                                       -- the server's own identity (pg_control_system), when it may be read
  floor_id bigint,                                        -- the facts of the copy: at most this id
  lo_tx    xid8,                                          -- and with transaction numbers from here
  hi_tx    xid8,                                          -- to here
  at       timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE run_stream ENABLE ROW LEVEL SECURITY;
ALTER TABLE run_stream FORCE ROW LEVEL SECURITY;

CREATE FUNCTION core_stream_server() RETURNS numeric LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN (SELECT c.system_identifier::numeric FROM pg_control_system() c);
EXCEPTION WHEN insufficient_privilege THEN RETURN NULL;
END$$;

-- Whether a fact is history of a copy this brain was restored from (run_stream), which the stream never gives. Read inside the stream's
-- own functions, which run as the owner.
CREATE FUNCTION core_stream_before(id bigint, tx xid8) RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT EXISTS (SELECT 1 FROM public.run_stream s WHERE core_stream_before.id <= s.floor_id AND core_stream_before.tx BETWEEN s.lo_tx AND s.hi_tx)
$$;

-- Called by the worker before its first window, with the place it kept (a transaction number, or NULL). A brain was restored from a copy
-- when it was read on another server before (its identity), when its kept place lies ahead of this server's numbers, or when any fact
-- does: no transaction of this server wrote it. The facts whose numbers lie ahead are history, and are kept out of the stream from now
-- on; every fact this server writes has a higher id than they. Facts of the copy that this server's numbers have already passed lie below
-- every place a reader keeps, so they are not read again either.
-- -> whether a restore was found now.
CREATE FUNCTION core_stream_restored(place numeric) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me numeric := public.core_stream_server(); s public.run_stream; kept boolean; lo xid8; hi xid8; ahead boolean;
BEGIN
  PERFORM public.core_run_worker();
  SELECT * INTO s FROM public.run_stream FOR UPDATE;
  kept := FOUND;
  -- ahead: at or past the xmax of the same statement's snapshot, which no fact committed on this server can be
  SELECT coalesce(place > pg_snapshot_xmax(pg_current_snapshot())::text::numeric, false)
      OR EXISTS (SELECT 1 FROM public.fact f WHERE f.tx >= pg_snapshot_xmax(pg_current_snapshot())) INTO ahead;
  IF kept AND NOT (s.server IS DISTINCT FROM me AND me IS NOT NULL AND s.server IS NOT NULL) AND NOT ahead THEN
    IF s.server IS NULL AND me IS NOT NULL THEN UPDATE public.run_stream SET server = me; END IF;
    RETURN false;
  END IF;
  IF NOT kept AND NOT ahead THEN
    INSERT INTO public.run_stream (server) VALUES (me);   -- the first read of this brain: nothing ahead to keep out
    RETURN false;
  END IF;
  SELECT min(f.tx) INTO lo FROM public.fact f WHERE f.tx >= pg_snapshot_xmax(pg_current_snapshot());
  SELECT max(f.tx) INTO hi FROM public.fact f;
  INSERT INTO public.run_stream AS r (server, floor_id, lo_tx, hi_tx)
  VALUES (me, (SELECT q.last_value FROM public.fact_id_seq q), lo, hi)
  ON CONFLICT (one) DO UPDATE SET server = EXCLUDED.server, at = now(),
    floor_id = CASE WHEN EXCLUDED.lo_tx IS NULL THEN r.floor_id ELSE EXCLUDED.floor_id END,
    lo_tx = CASE WHEN EXCLUDED.lo_tx IS NULL THEN r.lo_tx ELSE EXCLUDED.lo_tx END,
    hi_tx = CASE WHEN EXCLUDED.lo_tx IS NULL THEN r.hi_tx ELSE EXCLUDED.hi_tx END;
  RETURN true;
END$$;

GRANT EXECUTE ON FUNCTION core_stream_restored(numeric) TO core_app;
GRANT EXECUTE ON FUNCTION core_run_due(uuid, jsonb, timestamptz), core_run_due_queued(uuid, bigint), core_run_due_fill_more(int),
  core_run_kept_at(uuid, text), core_run_newer(uuid, bigint, text[]) TO core_app;
