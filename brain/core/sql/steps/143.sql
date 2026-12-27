-- What         work that was due is not lost without a word: a schedule keeps since when it has its present form and the newest slot
--              queued; the worker reads a place it kept by its key; a brain restored from a copy keeps the copy's history out of the stream
-- Rows         two new tables, run_due and run_stream, empty. The worker fills run_due beside its work, a batch at a time. No row that is
--              there is written, changed or deleted; node, link and fact are not touched
-- Access       nobody sees more or less: the tables have no policy and no right for the application, and are read only by the worker's
--              own functions. core_run_newer reads facts as its caller does. The stream gives nothing it did not give before, but the
--              history of a copy whose numbers this server has not reached yet
-- Way back     the program of step 136, as it was; no step undoes this one. It reads neither table, and core_stream answers it as before
--              but for the copy's history
-- from_sql: 65c96c68b6b24baf
-- compat_min: 56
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

-- The fill: at most lim automations that have a schedule and no row get one, since their current revision. How many it made; 0 when
-- none is left.
CREATE FUNCTION core_run_due_fill_more(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  PERFORM public.core_run_worker();
  INSERT INTO public.run_due (automation, schedule, since)
  SELECT x.id, x.s, x.at FROM (
    SELECT n.id, n.at, public.core_run_schedule(public.b2_json(n.body)->'trigger') AS s
      FROM public.node_head h JOIN public.node n ON n.id = h.node
     WHERE h.kind = 'Automation' AND NOT EXISTS (SELECT 1 FROM public.run_due d WHERE d.automation = h.node)
     ORDER BY h.node LIMIT least(greatest(coalesce(lim, 0), 0), 1000)) x
   WHERE x.s IS NOT NULL
  ON CONFLICT (automation) DO NOTHING;
  GET DIAGNOSTICS n = ROW_COUNT;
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

-- The stream keeps a copy's history out (reading/changes.sql)
CREATE OR REPLACE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))
         AND NOT public.core_stream_before(f.id, f.tx)),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- a holder's lapse half
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

CREATE OR REPLACE FUNCTION core_stream_part(lo numeric, after bigint, upto bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR upto IS NULL THEN RETURN; END IF;
  IF lo < 0 OR lo >= pg_snapshot_xmin(pg_current_snapshot())::text::numeric THEN
    RAISE EXCEPTION 'transaction % has not ended for every reader', lo USING ERRCODE = '22023';
  END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM public.fact f
       WHERE f.tx = lo::text::xid8 AND f.id > coalesce(after, 0) AND f.id <= upto
         AND (nodes IS NULL OR f.node = ANY (nodes))
         AND NOT public.core_stream_before(f.id, f.tx)),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- as core_stream
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;
