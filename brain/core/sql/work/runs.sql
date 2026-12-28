-- The runs of automations: what waits to run, what runs, and how each ended. A run is no record of knowledge: it is no node, is filed
-- nowhere, writes no fact and is in no search, so a brain that ran a million times reads its records as fast as one that ran once.
--   run        one row for each run, from the moment it is queued until it is let go. Its id is made from its automation and what started
--              it, so the same event or slot starts one run only, whichever process queues it
--   run_kept   the newest of what the worker says about a record: an automation's last run, where a reading of a source goes on, how far the
--              change stream was read. One row for each, written over
--   fact_all   the facts, and what run_kept holds as if it were facts. Whoever asks for an automation's last run reads it here, and may
--              read it as they might read the fact (access/who-sees.sql)
-- The runs are let go after runs_keep_days (operating/settings.sql); null: every run is kept. A run an outside event started that failed
-- is kept, and its event whole (work/events.sql), until an operator settles it (core_run_settle).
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
  tries      int NOT NULL DEFAULT 0,                      -- how often it was claimed: past core_run_tries it ends as failed
  ended      timestamptz,
  result     jsonb,
  said       jsonb                                        -- the run as its automation tells it
) WITH (fillfactor = 70);
CREATE INDEX run_open ON run (sched, seq) WHERE ended IS NULL;
CREATE INDEX run_open_order ON run (ord, sched, seq) WHERE ended IS NULL AND ord IS NOT NULL;
CREATE INDEX run_ended ON run (ended) WHERE ended IS NOT NULL;
CREATE INDEX run_of ON run (automation, seq);
CREATE INDEX run_event ON run ((body->'input'->'event')) WHERE body->'input' ? 'event';   -- the runs an outside event started

-- What a run's steps left to say, for whoever looks for a fault: one row each, so a note never writes the ones before it again. They end with the run.
CREATE TABLE run_note (
  run  uuid   NOT NULL REFERENCES run ON DELETE CASCADE,
  n    bigint NOT NULL GENERATED ALWAYS AS IDENTITY,
  body jsonb  NOT NULL,
  PRIMARY KEY (run, n)
);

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
CREATE INDEX run_kept_stream_place ON run_kept (since) WHERE slot = 'stream_place';   -- the ends read the oldest place without the rest

ALTER TABLE run ENABLE ROW LEVEL SECURITY;                -- no policy: only the owner's functions read them
ALTER TABLE run FORCE ROW LEVEL SECURITY;
ALTER TABLE run_note ENABLE ROW LEVEL SECURITY;
ALTER TABLE run_note FORCE ROW LEVEL SECURITY;
ALTER TABLE run_kept ENABLE ROW LEVEL SECURITY;
ALTER TABLE run_kept FORCE ROW LEVEL SECURITY;

CREATE VIEW fact_all AS
  SELECT f.node, f.id, f.body, f.source, f.by, f.at FROM fact f
  UNION ALL SELECT k.node, k.id, k.body, 'worker'::text, k.by, k.at FROM run_kept k;

-- ---- A run is queued, taken, held, ended
-- True when it is new. One that is there, waiting or ended, is left as it is.
CREATE FUNCTION core_run_queue(automation uuid, body jsonb) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_run_worker(); x uuid := public.core_key_id_of(me, 'work:' || automation::text || '/' || (body->>'trigger'));
BEGIN
  IF x IS NULL THEN RAISE EXCEPTION 'a run names its automation and what started it' USING ERRCODE = '22023'; END IF;
  INSERT INTO public.run (id, automation, body, by, sched, ord)
  VALUES (x, automation, body, me, left(body->>'trigger', 6) IN ('every/', 'daily/'), nullif(left(body->>'order', 80), '')) ON CONFLICT DO NOTHING;
  RETURN FOUND;
END$$;

-- How often a run is claimed before it ends as failed: one whose worker stops each time it runs would otherwise run, and call out, for good.
CREATE FUNCTION core_run_tries() RETURNS int LANGUAGE sql IMMUTABLE AS 'SELECT 5';

-- The next run, held for so many seconds: an event's run before a schedule's, each in the order they were queued. In order: never one
-- while an earlier open one has the same "order". A run claimed core_run_tries() times whose lease ran out again ends as failed instead
-- (an outside event's is then kept until somebody settles it).
CREATE FUNCTION core_run_claim(seconds int, in_order boolean) RETURNS TABLE (item uuid, lease uuid, until timestamptz, body jsonb, by uuid, at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; t int;
BEGIN
  PERFORM public.core_run_worker();
  LOOP
    SELECT r.id, r.tries INTO x, t FROM public.run r
     WHERE r.ended IS NULL AND (r.until IS NULL OR r.until <= clock_timestamp())
       AND (NOT in_order OR r.ord IS NULL
            OR NOT EXISTS (SELECT 1 FROM public.run e WHERE e.ended IS NULL AND e.ord = r.ord AND (e.sched, e.seq) < (r.sched, r.seq)))
     ORDER BY r.sched, r.seq LIMIT 1 FOR UPDATE SKIP LOCKED;
    IF x IS NULL THEN RETURN; END IF;
    EXIT WHEN t < public.core_run_tries();
    UPDATE public.run r SET lease = NULL, until = NULL, ended = clock_timestamp(),
                            result = jsonb_build_object('ok', false, 'failed', 'its worker stopped each time it ran', 'tries', t)
     WHERE r.id = x;
  END LOOP;
  RETURN QUERY UPDATE public.run r SET lease = public.core_new_id(), until = clock_timestamp() + make_interval(secs => s), tries = r.tries + 1
    WHERE r.id = x RETURNING r.id, r.lease, r.until, r.body, r.by, r.at;
END$$;

-- Holds the row still. Refused unless the run is there, open, and the lease is its live one.
CREATE FUNCTION core_run_own(item uuid, lease uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE r record;
BEGIN
  PERFORM public.core_run_worker();
  SELECT * INTO r FROM public.run x WHERE x.id = item FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'no such run' USING ERRCODE = '23514'; END IF;
  IF r.ended IS NOT NULL THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF r.lease IS DISTINCT FROM lease OR r.until IS NULL OR r.until <= clock_timestamp() THEN
    RAISE EXCEPTION 'the lease is not the run''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
END$$;

CREATE FUNCTION core_run_done(item uuid, lease uuid, result jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_own(item, lease);
  UPDATE public.run r SET ended = clock_timestamp(), result = coalesce(core_run_done.result, '{}') WHERE r.id = item;
  DELETE FROM public.run_kept k WHERE k.run = item;
END$$;

-- Given back before it began: it may be taken again at once. False when the lease is no longer its own.
CREATE FUNCTION core_run_release(item uuid, lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_worker();
  UPDATE public.run r SET until = NULL, lease = NULL WHERE r.id = item AND r.ended IS NULL AND r.lease = core_run_release.lease AND r.until > clock_timestamp();
  RETURN FOUND;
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
      IF NOT FOUND AND body ? 'item' THEN   -- an item refused before it was queued; a turn with nothing to do stays in run_kept alone
        INSERT INTO public.run (id, automation, by, ended, said) VALUES (public.core_new_id(), item, me, clock_timestamp(), body);
      END IF;
    END IF;
    RETURN i;
  END IF;
  PERFORM 1 FROM public.run r WHERE r.id = item FOR KEY SHARE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  INSERT INTO public.run_note (run, body) SELECT item, core_run_said.body   -- at most 200, and 1,000 with the answers its later steps read
   WHERE (SELECT count(*) FROM (SELECT 1 FROM public.run_note o WHERE o.run = item LIMIT 1000) o)
         < CASE WHEN core_run_said.body->>'kind' = 'answer' THEN 1000 ELSE 200 END
  RETURNING n INTO i;
  RETURN coalesce(i, 0);   -- the note's n; 0 past the cap: said of the run all the same, and never written as a fact
END$$;

-- ---- Reading them: the worker, and the operator who looks for a fault
CREATE FUNCTION core_run_read(item uuid) RETURNS TABLE (id uuid, automation uuid, body jsonb, by uuid, at timestamptz, ended timestamptz, result jsonb, said jsonb, notes jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, r.automation, r.body, r.by, r.at, r.ended, r.result, r.said,
         coalesce((SELECT jsonb_agg(o.body ORDER BY o.n) FROM public.run_note o WHERE o.run = r.id), '[]') FROM public.run r
   WHERE r.id = item AND (SELECT public.core_work_keeps());
$$;

-- An automation's runs, newest first
CREATE FUNCTION core_runs_of(automation uuid, lim int) RETURNS TABLE (id uuid, body jsonb, at timestamptz, ended timestamptz, result jsonb, said jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT r.id, r.body, r.at, r.ended, r.result, r.said FROM public.run r
   WHERE r.automation = core_runs_of.automation AND (SELECT public.core_work_keeps())
   ORDER BY r.seq DESC LIMIT least(greatest(coalesce(lim, 50), 1), 200);
$$;

-- Whether a run of this event holds it whole: one that waits, runs, or failed and is not settled.
CREATE FUNCTION core_event_held(event bigint) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.run r WHERE r.body->'input' ? 'event' AND r.body->'input'->'event' = to_jsonb(event)
                    AND (r.ended IS NULL OR (r.result ? 'failed' AND NOT r.result ? 'settled')))
$$;

-- An operator settles a failed run: it is let go with the others after its term, and its event ends after its own.
CREATE FUNCTION core_run_settle(item uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_work_operator();
BEGIN
  UPDATE public.run r SET result = r.result || jsonb_build_object('settled', jsonb_build_object('by', me, 'at', clock_timestamp()))
   WHERE r.id = item AND r.result ? 'failed' AND NOT r.result ? 'settled';
  RETURN FOUND;
END$$;

-- ---- Their end
-- Before when no change is read again: an hour before the oldest place of the stream that still holds; while no place holds, the
-- oldest change still kept; while no place is kept at all, any time, as the worker then starts from now. What a change started
-- before it may end on its term (core_runs_end here, core_events_end in work/events.sql).
CREATE FUNCTION core_stream_oldest() RETURNS timestamptz LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.run_kept k WHERE k.slot = 'stream_place') THEN RETURN 'infinity'; END IF;
  RETURN coalesce((SELECT min(k.since) FROM public.run_kept k WHERE k.slot = 'stream_place' AND public.core_change_holds(k)),
                  now() - make_interval(days => coalesce(public.core_keep_days('change_keep_days'), 36500))) - interval '1 hour';
END$$;

-- Lets go at most lim runs that ended longer ago than runs_keep_days; how many it let go. Null: none. Never a run queued after the
-- stream's place last moved, or in the hour before: the change that started it may be read again, and would start it a second time.
-- A schedule's run is started by no change, so it goes after its term whether the stream moved or not.
-- Never a failed run of an outside event that nobody settled.
CREATE FUNCTION core_runs_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d int := public.core_keep_days('runs_keep_days'); n int;
BEGIN
  PERFORM public.core_work_keeper('runs');
  IF d IS NULL THEN RETURN 0; END IF;
  DELETE FROM public.run r WHERE r.id IN (
    SELECT o.id FROM public.run o WHERE o.ended < now() - make_interval(days => d)
       AND (o.sched OR o.at < public.core_stream_oldest())
       AND NOT coalesce(o.body->'input' ? 'event' AND o.result ? 'failed' AND NOT o.result ? 'settled', false)   -- a run with no input or result is no held event
     ORDER BY o.ended LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- What the worker applied
-- The hash of the declarations last applied to every Person (connections' declared rights): one row on the worker's own node, so a new
-- process or another replica applies them again only when they changed. Given a hash, it keeps it; it answers the kept one, or NULL.
CREATE FUNCTION core_declared_applied(hash text DEFAULT NULL) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_run_worker();
BEGIN
  IF hash IS NOT NULL THEN
    INSERT INTO public.run_kept AS k (node, slot, id, body, by, at, since)
    VALUES (me, 'declared', nextval('public.fact_id_seq'), jsonb_build_object('kind', 'declared', 'hash', hash), me, now(), now())
    ON CONFLICT ON CONSTRAINT run_kept_pkey DO UPDATE SET id = EXCLUDED.id, body = EXCLUDED.body, at = EXCLUDED.at, since = EXCLUDED.since;
  END IF;
  RETURN (SELECT k.body->>'hash' FROM public.run_kept k WHERE k.node = me AND k.slot = 'declared');
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_declared_applied(text) TO core_app;
GRANT EXECUTE ON FUNCTION core_run_queue(uuid, jsonb), core_run_claim(int, boolean), core_run_done(uuid, uuid, jsonb),
  core_run_release(uuid, uuid), core_run_read(uuid), core_runs_of(uuid, int), core_runs_end(int), core_run_settle(uuid) TO core_app;
