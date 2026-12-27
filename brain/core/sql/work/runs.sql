-- The runs of automations: what waits to run, what runs, and how each ended. A run is no record of knowledge: it is no node, is filed
-- nowhere, writes no fact and is in no search, so a brain that ran a million times reads its records as fast as one that ran once.
--   run        one row for each run, from the moment it is queued until it is let go. Its id is made from its automation and what started
--              it, so the same event or slot starts one run only, whichever process queues it
--   run_kept   the newest of what the worker says about a record: an automation's last run, where a reading of a source goes on, how far the
--              change stream was read. One row for each, written over
--   fact_all   the facts, and what run_kept holds as if it were facts. Whoever asks for an automation's last run reads it here, and may
--              read it as they might read the fact (access/who-sees.sql)
-- A run queued before these tables were there is a node in worker:queue (work/queue.sql). It stays as it is and is run first.
-- The runs are let go after runs_keep_days, a core setting. Unset, every run is kept.
SET ROLE core_owner;

CREATE TABLE run (
  id         uuid PRIMARY KEY,
  automation uuid NOT NULL,
  body       jsonb,                                       -- what was queued; none for a run refused before it could be
  by         uuid NOT NULL,
  at         timestamptz NOT NULL DEFAULT now(),
  seq        bigint NOT NULL GENERATED ALWAYS AS IDENTITY,   -- the order they were queued in
  sched      boolean NOT NULL DEFAULT false,              -- a schedule's: taken after every event's
  ord        text,                                        -- the runs of one "order" go one after the other
  lease      uuid,
  until      timestamptz,
  ended      timestamptz,
  result     jsonb,
  said       jsonb,                                       -- the run as its automation tells it
  notes      jsonb NOT NULL DEFAULT '[]'                  -- what its steps left to say, for whoever looks for a fault
) WITH (fillfactor = 70);
CREATE INDEX run_open ON run (sched, seq) WHERE ended IS NULL;
CREATE INDEX run_open_order ON run (ord, sched, seq) WHERE ended IS NULL AND ord IS NOT NULL;
CREATE INDEX run_ended ON run (ended) WHERE ended IS NOT NULL;
CREATE INDEX run_of ON run (automation, seq);

CREATE TABLE run_kept (
  node   uuid NOT NULL,
  slot   text NOT NULL,                                   -- which of the things said about the node: core_run_slot
  id     bigint NOT NULL,                                 -- from the facts' own counter, so both sort together
  body   jsonb NOT NULL,
  by     uuid NOT NULL,
  at     timestamptz NOT NULL,
  run    uuid,                                            -- holds only until this run ends
  since  timestamptz NOT NULL,                            -- since when the stream's place is the same
  PRIMARY KEY (node, slot)
) WITH (fillfactor = 50, autovacuum_vacuum_scale_factor = 0.05);
CREATE INDEX run_kept_newest ON run_kept (node, id);
CREATE INDEX run_kept_kind ON run_kept ((body->>'kind'), node);
CREATE INDEX run_kept_last ON run_kept (node, (body->>'kind'), at, id);   -- as fact_kind_newest
CREATE INDEX run_kept_run ON run_kept (run) WHERE run IS NOT NULL;

ALTER TABLE run ENABLE ROW LEVEL SECURITY;                -- no policy: only the owner's functions read them
ALTER TABLE run FORCE ROW LEVEL SECURITY;
ALTER TABLE run_kept ENABLE ROW LEVEL SECURITY;
ALTER TABLE run_kept FORCE ROW LEVEL SECURITY;

CREATE VIEW fact_all AS
  SELECT f.node, f.id, f.body, f.source, f.by, f.at FROM fact f
  UNION ALL SELECT k.node, k.id, k.body, 'worker'::text, k.by, k.at FROM run_kept k;

-- ---- Who may
CREATE FUNCTION core_run_worker() RETURNS uuid LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller();
BEGIN
  IF me IS NULL OR me IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'runs are the worker''s' USING ERRCODE = '42501'; END IF;
  RETURN me;
END$$;

-- ---- A run is queued, taken, held, ended
-- True when it is new. One that is there, in either form, is left as it is.
CREATE FUNCTION core_run_queue(automation uuid, body jsonb) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_run_worker(); k text := 'work:' || automation::text || '/' || (body->>'trigger'); x uuid := public.core_key_id_of(me, k);
BEGIN
  IF x IS NULL THEN RAISE EXCEPTION 'a run names its automation and what started it' USING ERRCODE = '22023'; END IF;
  IF EXISTS (SELECT 1 FROM public.node n WHERE n.id IN (x, public.core_key_id_of(public.core_operator(), k))) THEN RETURN false; END IF;
  INSERT INTO public.run (id, automation, body, by, sched, ord)
  VALUES (x, automation, body, me, left(body->>'trigger', 6) IN ('every/', 'daily/'), nullif(left(body->>'order', 80), '')) ON CONFLICT DO NOTHING;
  RETURN FOUND;
END$$;

-- The next run, held for so many seconds: what still waits in worker:queue first, then an event's run before a schedule's, each in the
-- order they were queued. by and at are NULL for one from worker:queue: it is a node, and says so itself. In order: never one while an
-- earlier open one has the same "order".
CREATE FUNCTION core_run_claim(seconds int, in_order boolean) RETURNS TABLE (item uuid, lease uuid, until timestamptz, body jsonb, by uuid, at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s int := greatest(least(coalesce(seconds, 60), 3600), 1); q uuid; x uuid;
BEGIN
  PERFORM public.core_run_worker();
  q := public.core_key_id_of(public.core_operator(), 'worker:queue');
  IF EXISTS (SELECT 1 FROM public.queue_open o WHERE o.queue = q) AND public.core_may_see(q) THEN
    SELECT c.item, c.lease, c.until INTO item, lease, until FROM public.core_claim_next(q, s, in_order) c;
    IF item IS NOT NULL THEN
      body := (SELECT public.b2_json(n.body) FROM public.node n WHERE n.id = item);
      RETURN NEXT; RETURN;
    END IF;
  END IF;
  SELECT r.id INTO x FROM public.run r
   WHERE r.ended IS NULL AND (r.until IS NULL OR r.until <= clock_timestamp())
     AND (NOT in_order OR r.ord IS NULL OR NOT (
           EXISTS (SELECT 1 FROM public.run e WHERE e.ended IS NULL AND e.ord = r.ord AND (e.sched, e.seq) < (r.sched, r.seq))
           OR EXISTS (SELECT 1 FROM public.queue_open o WHERE o.queue = q AND o.ord = r.ord)))
   ORDER BY r.sched, r.seq LIMIT 1 FOR UPDATE SKIP LOCKED;
  IF x IS NULL THEN RETURN; END IF;
  RETURN QUERY UPDATE public.run r SET lease = public.core_new_id(), until = clock_timestamp() + make_interval(secs => s)
    WHERE r.id = x RETURNING r.id, r.lease, r.until, r.body, r.by, r.at;
END$$;

-- Holds the row still. False: it is a run of the older form, whose lease and result are facts. Refused unless the lease is live.
CREATE FUNCTION core_run_own(item uuid, lease uuid) RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  PERFORM public.core_run_worker();
  SELECT * INTO r FROM public.run x WHERE x.id = item FOR UPDATE;
  IF NOT FOUND THEN RETURN false; END IF;
  IF r.ended IS NOT NULL THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF r.lease IS DISTINCT FROM lease OR r.until IS NULL OR r.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the run''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
  RETURN true;
END$$;

CREATE FUNCTION core_run_renew(item uuid, lease uuid, seconds int) RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  IF NOT public.core_run_own(item, lease) THEN RETURN public.core_renew(item, lease, seconds); END IF;
  UPDATE public.run r SET until = greatest(r.until, clock_timestamp() + make_interval(secs => greatest(least(coalesce(seconds, 60), 3600), 1)))
   WHERE r.id = item RETURNING r.until INTO u;
  RETURN u;
END$$;

CREATE FUNCTION core_run_done(item uuid, lease uuid, result jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_run_own(item, lease) THEN
    UPDATE public.run r SET ended = clock_timestamp(), result = coalesce(core_run_done.result, '{}') WHERE r.id = item;
  ELSE
    PERFORM public.core_done(item, lease, result);
  END IF;
  DELETE FROM public.run_kept k WHERE k.run = item;
END$$;

-- Given back before it began: it may be taken again at once. False when the lease is no longer its own.
CREATE FUNCTION core_run_release(item uuid, lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_worker();
  UPDATE public.run r SET until = NULL, lease = NULL WHERE r.id = item AND r.ended IS NULL AND r.lease = core_run_release.lease AND r.until > clock_timestamp();
  IF FOUND THEN RETURN true; END IF;
  RETURN NOT EXISTS (SELECT 1 FROM public.run r WHERE r.id = item) AND public.core_release(item, lease);
END$$;

-- The version before asks for its work with core_claim, and knows runs only as records in worker:queue. When the worker asks so, each run that
-- waits here and that nobody holds becomes that record, once, in the order they were queued. A version that knows this table never asks so.
CREATE FUNCTION core_run_back(queue uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record; x uuid;
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() OR queue IS DISTINCT FROM public.core_key_id_of(public.core_operator(), 'worker:queue') THEN RETURN; END IF;
  PERFORM public.core_kind_locks('{5}', '{}');      -- up to 500 filings: the lock of `in` links alone first, as an install takes it
  FOR r IN SELECT * FROM public.run o WHERE o.ended IS NULL AND (o.until IS NULL OR o.until <= clock_timestamp()) ORDER BY o.seq LIMIT 500 FOR UPDATE SKIP LOCKED LOOP
    DELETE FROM public.run o WHERE o.id = r.id;
    SELECT k.id INTO x FROM public.core_node_key('work:' || r.automation::text || '/' || (r.body->>'trigger'), r.body::text) k;
    IF x IS DISTINCT FROM r.id THEN RAISE EXCEPTION 'the run % has another id as a record: %', r.id, x; END IF;
    INSERT INTO public.link (src, dst, kind) VALUES (x, queue, 5) ON CONFLICT DO NOTHING;
    INSERT INTO public.queue_open (queue, item) SELECT core_run_back.queue, x WHERE NOT public.core_item_done(x) ON CONFLICT DO NOTHING;   -- filed before
  END LOOP;
END$$;

-- ---- What is said of it
-- The newest of these is kept, under this name; NULL: not such a record. A run that looked and found nothing to do has a name of its own,
-- so that it does not hide the last one that did something.
CREATE FUNCTION core_run_slot(b jsonb) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE
    WHEN b->>'kind' = 'run' AND NOT b ? 'filed_on' THEN CASE WHEN b->'items' = '0' AND NOT b ? 'item' AND b->>'state' = 'done' THEN 'run idle' ELSE 'run' END
    WHEN b->>'kind' = 'cursor' THEN concat_ws(' ', 'cursor', b->>'mapping', b->>'item')
    WHEN left(b->>'kind', 7) = 'cursor:' OR b->>'kind' = 'stream_place' THEN b->>'kind' END
$$;

-- For core_worker_record (work/worker.sql), which has asked whether the worker may: the record's number, NULL when it belongs in no table here.
CREATE FUNCTION core_run_said(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE slot text := public.core_run_slot(body); i bigint; me uuid := public.core_caller(); of uuid;
BEGIN
  IF slot IS NOT NULL THEN
    i := nextval('public.fact_id_seq');
    INSERT INTO public.run_kept AS k (node, slot, id, body, by, at, run, since)
    VALUES (item, slot, i, body, me, now(), CASE WHEN body->>'kind' = 'cursor' THEN (body->>'item')::uuid END, now())
    ON CONFLICT ON CONSTRAINT run_kept_pkey DO UPDATE SET id = EXCLUDED.id, body = EXCLUDED.body, by = EXCLUDED.by, at = EXCLUDED.at, run = EXCLUDED.run,
      since = CASE WHEN k.body = EXCLUDED.body THEN k.since ELSE EXCLUDED.since END;
    IF body->>'kind' = 'run' THEN
      of := (body->>'item')::uuid;
      UPDATE public.run r SET said = core_run_said.body WHERE r.id = of AND r.automation = core_run_said.item;
      IF NOT FOUND THEN
        INSERT INTO public.run (id, automation, by, ended, said) VALUES (public.core_new_id(), item, me, clock_timestamp(), body);
      END IF;
    END IF;
    RETURN i;
  END IF;
  UPDATE public.run r SET notes = r.notes || jsonb_build_array(core_run_said.body)
   WHERE r.id = item AND (jsonb_array_length(r.notes) < 200 OR core_run_said.body->>'kind' = 'answer');
  IF FOUND OR EXISTS (SELECT 1 FROM public.run r WHERE r.id = item) THEN RETURN nextval('public.fact_id_seq'); END IF;
  RETURN NULL;
END$$;

-- ---- Reading them: the worker, and the operator who looks for a fault
CREATE FUNCTION core_run_read(item uuid) RETURNS TABLE (id uuid, automation uuid, body jsonb, by uuid, at timestamptz, ended timestamptz, result jsonb, said jsonb, notes jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, r.automation, r.body, r.by, r.at, r.ended, r.result, r.said, r.notes FROM public.run r
   WHERE r.id = item AND (SELECT public.core_caller() = public.core_worker() OR public.core_is_operator(public.core_caller()));
$$;

-- An automation's runs, newest first
CREATE FUNCTION core_runs_of(automation uuid, lim int) RETURNS TABLE (id uuid, body jsonb, at timestamptz, ended timestamptz, result jsonb, said jsonb, notes jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, r.body, r.at, r.ended, r.result, r.said, r.notes FROM public.run r
   WHERE r.automation = core_runs_of.automation AND (SELECT public.core_caller() = public.core_worker() OR public.core_is_operator(public.core_caller()))
   ORDER BY r.seq DESC LIMIT least(greatest(coalesce(lim, 50), 1), 200);
$$;

-- ---- Their end
-- Lets go at most lim runs that ended longer ago than runs_keep_days; how many it let go. Unset: none. Never a run queued after the
-- stream's place last moved, or in the hour before: the change that started it may be read again, and would start it a second time.
CREATE FUNCTION core_runs_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; n int;
BEGIN
  PERFORM public.core_run_worker();
  SELECT s.value INTO d FROM public.core_setting s WHERE s.key = 'runs_keep_days';
  IF d IS NULL OR jsonb_typeof(d) <> 'number' THEN RETURN 0; END IF;
  DELETE FROM public.run r WHERE r.id IN (
    SELECT o.id FROM public.run o WHERE o.ended < now() - make_interval(days => (d #>> '{}')::int)
       AND o.at < coalesce((SELECT min(k.since) FROM public.run_kept k WHERE k.slot = 'stream_place'), '-infinity') - interval '1 hour'
     ORDER BY o.ended LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_run_queue(uuid, jsonb), core_run_claim(int, boolean), core_run_renew(uuid, uuid, int), core_run_done(uuid, uuid, jsonb),
  core_run_release(uuid, uuid), core_run_read(uuid), core_runs_of(uuid, int), core_runs_end(int) TO core_app;
