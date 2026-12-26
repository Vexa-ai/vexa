-- What         the runs of automations keep to tables of their own, and are no records any more
-- Rows         three things are new: the tables run and run_kept, empty, and the view fact_all. No row that is there is written, changed or
--              deleted: a run made before stays the record it is, and one that waits is run first
-- Access       nobody sees more or less. An automation's last run is read by whoever may read the automation, as its fact was. The runs
--              themselves were records only the worker and the operator could open; now they are read by the same two through core_run_read
--              and core_runs_of, and the tables are closed to the application
-- Way back     the program of step 135, as it was; no step undoes this one. It reads what run_kept holds, starts nothing again that ran here,
--              and when it asks for work, the runs that wait here become the records it knows (core_run_back)
-- from_sql: 958aa950d2685bb0
-- compat_min: 56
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

CREATE OR REPLACE FUNCTION core_worker_record(item uuid, body jsonb) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r bigint;
BEGIN
  IF public.core_worker() IS NULL THEN
    IF public.core_caller() IS DISTINCT FROM public.core_operator() OR NOT public.core_may_change(item) THEN
      RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
    END IF;
  ELSIF public.core_caller() IS DISTINCT FROM public.core_worker()
     OR NOT (public.core_may_change(item) OR EXISTS (SELECT 1 FROM public.run x WHERE x.id = item)
             OR (EXISTS (SELECT 1 FROM public.node n WHERE n.id = item AND public.b2_json(n.body)->>'kind' = 'Automation')
                 AND EXISTS (SELECT 1 FROM public.link l JOIN public.landed d ON d.setup = l.dst
                              WHERE l.src = item AND l.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = d.setup)
                                AND (d.scope = '00000000-0000-0000-0000-000000000001'::uuid
                                     OR EXISTS (SELECT 1 FROM public.core_place p JOIN public.core_creator c ON c.node = item AND c.holder = p.keeper WHERE p.id = d.scope))))) THEN
    RAISE EXCEPTION 'worker records are written by the worker only' USING ERRCODE = '42501';
  END IF;
  IF public.core_worker() IS NOT NULL THEN r := public.core_run_said(item, body); END IF;     -- of a run: work/runs.sql
  IF r IS NULL THEN INSERT INTO public.fact (node, body, source) VALUES (item, body, 'worker') RETURNING id INTO r; END IF;
  RETURN r;
END$$;

CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_back(queue);
  RETURN QUERY SELECT * FROM public.core_claim_next(queue, seconds, false);
END$$;

CREATE OR REPLACE FUNCTION core_claim_in_order(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_back(queue);
  RETURN QUERY SELECT * FROM public.core_claim_next(queue, seconds, true);
END$$;

CREATE OR REPLACE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.src FOR SHARE;
    IF NOT public.core_item_done(NEW.src) AND NOT EXISTS (SELECT 1 FROM public.run r WHERE r.id = NEW.src) THEN   -- a run of work/runs.sql is not queued twice
      INSERT INTO public.queue_open (queue, item) VALUES (NEW.dst, NEW.src) ON CONFLICT DO NOTHING;
    END IF;
  ELSE
    DELETE FROM public.queue_open WHERE queue = OLD.dst AND item = OLD.src;
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_queue_open_rebuilt() RETURNS TABLE (queue uuid, item uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.dst, k.src FROM public.link k WHERE k.kind = 5
     AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done')
     AND NOT EXISTS (SELECT 1 FROM public.run r WHERE r.id = k.src)
$$;

CREATE OR REPLACE FUNCTION core_node_page(x uuid, before bigint, kinds text[], lim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off SET enable_sort = off SET enable_incremental_sort = off AS $$
#variable_conflict use_column
DECLARE c boolean; res text[];
BEGIN
  IF x IS NULL OR lim IS NULL OR lim < 1 THEN RETURN; END IF;
  SELECT a.chg INTO c FROM public.core_access(ARRAY[x]) a;
  IF NOT FOUND THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  -- with kinds, when the node has fewer than 256 facts of them (counted in a kind index, at most 256 entries read: the count asks for no
  -- order, since one the index at hand does not have would read them all first), those facts are read from that index and sorted by id: the
  -- same answer, however far back they are. Sorting is off where an index gives the order, so a node's thousands of facts of a kind are not
  -- all read for its newest. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so every newer fact of the
  -- node was read to find one (a kind with 30 facts, the oldest of a node's 150,000, the whole call: 4,327 buffers, 23 ms; now 39, 0.5 ms). With 256
  -- or more, and without kinds, the walk as before (a kind that common is met soon, newest first).
  IF kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE f.node = x AND f.body->>'kind' = ANY (kinds) LIMIT 256) k) < 256 THEN
    RETURN QUERY
      SELECT n.id, n.body, n.rev, n.by, n.at, c,
             (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f WHERE f.node = x AND f.body->>'kind' = ANY (kinds))
                SELECT k.id, k.body, k.source, k.by, k.at FROM k
                 WHERE (before IS NULL OR k.id < before) AND (c OR NOT public.core_fact_change_only(k.source, k.body, res))
                 ORDER BY k.id DESC LIMIT lim) f)
        FROM public.node n WHERE n.id = x;
    RETURN;
  END IF;
  RETURN QUERY
    SELECT n.id, n.body, n.rev, n.by, n.at, c,
           (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
              SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
               WHERE f.node = x AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                 AND (c OR NOT public.core_fact_change_only(f.source, f.body, res))
               ORDER BY f.id DESC LIMIT lim) f)
      FROM public.node n WHERE n.id = x;
END$$;

CREATE OR REPLACE FUNCTION core_node_ends(ids uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF ids IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a),
    e AS MATERIALIZED (
      SELECT n.id, CASE WHEN sum(octet_length(n.body)) OVER (ORDER BY n.id) <= cap THEN n.body END AS body, n.rev, n.by, n.at, v.chg
        FROM v JOIN public.node n ON n.id = v.id)
    SELECT e.id, e.body, e.rev, e.by, e.at, lf.f, octet_length(lf.f::text)
      FROM e LEFT JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
                 WHERE f.node = e.id AND (e.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND e.body IS NOT NULL AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf ON true
     ORDER BY e.id;
END$$;

CREATE OR REPLACE FUNCTION core_last_facts(ids uuid[], kinds text[], scan int)
RETURNS TABLE (node uuid, id bigint, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR kinds IS NULL OR scan IS NULL OR scan < 1 THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT v.id, lf.id, lf.body, lf.source, lf.by, lf.at
      FROM v CROSS JOIN LATERAL (
        SELECT f.id, f.body, f.source, f.by, f.at
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
                 WHERE f.node = v.id AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf;
END$$;

CREATE OR REPLACE FUNCTION core_nodes_read(ids uuid[], before bigint, kinds text[], flim int, lk int, ek text[], la_dir text, la_kind smallint, la_id uuid,
                                llim int, lend boolean, gvia boolean, gend boolean, ga_dst uuid, ga_holder uuid, ga_kind smallint, glim int)
RETURNS TABLE (id uuid, body text, rev int, by uuid, at timestamptz, can_change boolean, facts json, links json, grants json, grants_hidden json, ended timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off SET enable_sort = off SET enable_incremental_sort = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        g uuid[]; res text[];
BEGIN
  IF me IS NULL OR ids IS NULL OR flim IS NULL OR flim < 1 OR public.core_caller_ended() THEN RETURN; END IF;   -- as core_access
  g := ARRAY(SELECT me UNION ALL SELECT c.anc FROM public.closure c WHERE c.node = me AND c.kind = 1
             UNION ALL SELECT '00000000-0000-0000-0000-000000000001'::uuid);
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ids) a)
    SELECT n.id, n.body, n.rev, n.by, n.at, v.chg,
           -- the kind probe of core_node_page, per node. With kinds, when the node has fewer than 256 facts of them
           -- (counted in a kind index in no order, at most 256 entries read), those facts are read from that index and
           -- sorted by id: the same answer. Before, the kinds were only a filter on the walk of fact_pkey (node, id) newest first, so a
           -- kind the node has few or none of read every fact of the node. With 256 or more, or no kinds, the walk as before.
           CASE WHEN kinds IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds) LIMIT 256) k) < 256
           THEN (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   WITH k AS MATERIALIZED (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f WHERE f.node = v.id AND f.body->>'kind' = ANY (kinds))
                   SELECT k.id, k.body, k.source, k.by, k.at FROM k
                    WHERE (before IS NULL OR k.id < before) AND (v.chg OR NOT public.core_fact_change_only(k.source, k.body, res))
                    ORDER BY k.id DESC LIMIT flim) f)
           ELSE (SELECT coalesce(json_agg(f ORDER BY f.id DESC), '[]') FROM (
                   SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
                    WHERE f.node = v.id AND (before IS NULL OR f.id < before) AND (kinds IS NULL OR f.body->>'kind' = ANY (kinds))
                      AND (v.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                    ORDER BY f.id DESC LIMIT flim) f) END,
           (SELECT coalesce(json_agg(json_strip_nulls(json_build_object('id', x.id, 'kind', x.kind, 'dir', x.dir, 'until', x.until,
                     'by', x.by, 'at', x.at, 'readable', x.readable,
                     'ended', CASE WHEN x.readable AND EXISTS (SELECT 1 FROM public.node_end e WHERE e.node = x.id) THEN true END)) ORDER BY x.o), '[]')
              FROM public.core_link_win(v.id, v.chg, me, g, lk, ek, la_dir, la_kind, la_id, llim, lend)
                   WITH ORDINALITY AS x(id, kind, dir, until, by, at, readable, o)),
           gr.grants, gr.hidden,
           (SELECT e.at FROM public.node_end e WHERE e.node = v.id)
      FROM v JOIN public.node n ON n.id = v.id
      CROSS JOIN LATERAL public.core_grants_of(v.id, me, g, gvia, gend, ga_dst, ga_holder, ga_kind, glim) gr;
END$$;

CREATE OR REPLACE FUNCTION core_nodes_far(nodes uuid[], far uuid[], cap bigint, kinds text[], scan int)
RETURNS TABLE (node uuid, id uuid, body text, rev int, by uuid, at timestamptz, last_fact json, last_size int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan SET enable_bitmapscan = off AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nodes IS NULL OR far IS NULL OR cap IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (SELECT DISTINCT u.nd, u.e FROM unnest(nodes, far) AS u(nd, e) WHERE u.nd IS NOT NULL AND u.e IS NOT NULL),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT p.e FROM p)) a),
    e AS MATERIALIZED (
      SELECT p.nd, n.id, CASE WHEN sum(octet_length(n.body)) OVER (PARTITION BY p.nd ORDER BY n.id) <= cap THEN n.body END AS body,
             n.rev, n.by, n.at, v.chg
        FROM p JOIN v ON v.id = p.e JOIN public.node n ON n.id = v.id),
    l AS MATERIALIZED (
      SELECT k.id, lf.f FROM (SELECT DISTINCT e.id, e.chg FROM e WHERE e.body IS NOT NULL) k CROSS JOIN LATERAL (
        SELECT json_build_object('id', f.id, 'body', f.body, 'source', f.source, 'by', f.by, 'at', f.at) AS f
          FROM (SELECT f.id, f.body, f.source, f.by, f.at FROM public.fact_all f
                 WHERE f.node = k.id AND (k.chg OR NOT public.core_fact_change_only(f.source, f.body, res))
                 ORDER BY f.id DESC LIMIT scan) f
         WHERE kinds IS NOT NULL AND scan >= 1 AND f.body->>'kind' = ANY (kinds)
         ORDER BY f.id DESC LIMIT 1) lf)
    SELECT e.nd, e.id, e.body, e.rev, e.by, e.at, CASE WHEN e.body IS NOT NULL THEN l.f END,
           CASE WHEN e.body IS NOT NULL THEN octet_length(l.f::text) END
      FROM e LEFT JOIN l ON l.id = e.id
     ORDER BY e.nd, e.id;
END$$;

CREATE OR REPLACE FUNCTION core_rec_facts(r jsonb, n uuid, fk text[], chg boolean, res text[]) RETURNS jsonb LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp SET enable_sort = off SET enable_incremental_sort = off AS $$
  SELECT CASE WHEN fk IS NULL OR cardinality(fk) = 0 OR r IS NULL OR jsonb_typeof(r) <> 'object' THEN r
    ELSE r || jsonb_build_object('facts', coalesce((
      SELECT jsonb_object_agg(k.k, f.b) FROM unnest(fk) k(k), LATERAL (
        SELECT CASE WHEN jsonb_typeof(ff.body) = 'object' THEN ff.body ELSE '{}'::jsonb END
               || jsonb_build_object('at', to_char(ff.at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')) AS b
          FROM public.fact_all ff
         WHERE ff.node = n AND (ff.body ->> 'kind') = k.k
           AND (coalesce(chg, false) OR NOT public.core_fact_change_only(ff.source, ff.body, coalesce(res, '{}'::text[])))
         ORDER BY ff.at DESC, ff.id DESC LIMIT 1) f), '{}'::jsonb)) END
$$;

CREATE OR REPLACE FUNCTION core_find(kind text, words text, cond jsonb, inside uuid, held uuid, hk smallint, ended boolean,
                          below bigint, up boolean, lim int, scan int)
RETURNS TABLE (id uuid, seq bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        ws text[] := public.core_terms(words); t1 text; more text[]; ks uuid[]; cn uuid[]; cs bigint[]; rid uuid[] := '{}'; rs bigint[] := '{}';
        bx uuid[]; bs bigint[]; p int := 1; blk int; slow boolean := false;
        fk text[] := public.core_where_fact_kinds(cond); res text[];   -- the fact kinds the where reads (record.facts.<kind>)
        ofld text := CASE WHEN kind IS NOT NULL AND words IS NULL AND cond IS NOT NULL THEN public.core_order_field(kind, cond) END;
        fx text := public.core_where_needs_fact(cond);   -- a fact kind the where needs on every match, or NULL
        tm boolean := current_setting('core.timing', true) = 'on'; t0 timestamptz := clock_timestamp();   -- its steps timed
BEGIN
  IF me IS NULL OR public.core_caller_ended() OR coalesce(lim, 0) < 1 OR coalesce(scan, 0) < 1 OR (hk IS NOT NULL AND hk NOT IN (2, 3))
     OR (words IS NOT NULL AND coalesce(cardinality(ws), 0) = 0) THEN RETURN; END IF;
  t1 := coalesce(ws[1], '#kind:' || kind, '#all');
  more := ws[2:] || CASE WHEN kind IS NOT NULL AND ws[1] IS NOT NULL THEN ARRAY['#kind:' || kind] ELSE '{}'::text[] END;
  IF inside IS NOT NULL THEN
    IF NOT public.core_may_see(inside) THEN RETURN; END IF;
    ks := ARRAY[inside];
  ELSIF held IS NOT NULL THEN
    IF NOT held = ANY (public.core_groups()) THEN RETURN; END IF;
    ks := ARRAY[held];
  ELSE
    ks := public.core_find_keys(me, ended);
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.keys', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  -- the candidates: per key the next `scan` entries past the cursor, read from the index in its own direction (two statements: an
  -- ORDER BY over a CASE would sort), one per node (DISTINCT ON seq), merged, the first `scan` in order
  IF ofld IS NOT NULL THEN   -- the where bounds a field the kind's Type lists: its index range is the candidates (reading/index-fields.sql)
    SELECT array_agg(o.node ORDER BY o.i), array_agg(o.seq ORDER BY o.i) INTO cn, cs
      FROM public.core_order_cands(kind, ofld, cond, below, up, scan) WITH ORDINALITY o(seq, node, i);
  ELSIF NOT EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done) THEN   -- the fill runs (3c): the same candidates, read slower
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq > below ORDER BY g.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
          SELECT g.seq, g.node FROM public.core_find_gap(kk.id, t1, more) g WHERE below IS NULL OR g.seq < below ORDER BY g.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
        ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF fx IS NOT NULL AND (SELECT count(*) FROM (SELECT 1 FROM public.fact_all f WHERE (f.body ->> 'kind') = fx LIMIT 4096) q) < 4096 THEN
    -- few facts of the kind the where needs (counted in fact_kind_node, at most 4096 read): the same candidates as the walk
    -- below, reached from those facts' nodes (search_idx_node) instead of every entry of t1 under each key: the same keys, term,
    -- cursor and other terms (each judged under its own key), one per seq, the first `scan` in order. Then the same filters
    IF up THEN
      SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq LIMIT scan) x;
    ELSE
      SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
        SELECT DISTINCT ON (y.seq) y.seq, y.node FROM ((
        SELECT DISTINCT ON (s.seq) s.seq, s.node FROM (SELECT DISTINCT f.node FROM public.fact_all f WHERE (f.body ->> 'kind') = fx) fn
          JOIN public.search_idx s ON s.node = fn.node
         WHERE s.key = ANY (ks) AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = s.key AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan)
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y ORDER BY y.seq DESC LIMIT scan) x;
    END IF;
  ELSIF up THEN
    SELECT array_agg(x.node ORDER BY x.seq), array_agg(x.seq ORDER BY x.seq) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq > below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq > below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq LIMIT scan) x;
  ELSE
    SELECT array_agg(x.node ORDER BY x.seq DESC), array_agg(x.seq ORDER BY x.seq DESC) INTO cn, cs FROM (
      SELECT DISTINCT ON (y.seq) y.seq, y.node FROM (SELECT y0.seq, y0.node FROM unnest(ks) kk(id), LATERAL (
        SELECT s.seq, s.node FROM public.search_idx s
         WHERE s.key = kk.id AND s.term = t1 AND s.seq IS NOT NULL AND (below IS NULL OR s.seq < below)
           AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = s.node AND (ff.body ->> 'kind') = fx))
           AND NOT EXISTS (SELECT 1 FROM unnest(more) w(t) WHERE NOT EXISTS (
                 SELECT 1 FROM public.search_idx s2 WHERE s2.key = kk.id AND s2.term = w.t AND s2.seq = s.seq))
         ORDER BY s.seq DESC LIMIT scan) y0
          UNION ALL (SELECT q.seq, q.node FROM public.core_find_queued(ks, t1, more) q WHERE (below IS NULL OR q.seq < below) AND (fx IS NULL OR EXISTS (SELECT 1 FROM public.fact_all ff WHERE ff.node = q.node AND (ff.body ->> 'kind') = fx)) ORDER BY q.seq DESC LIMIT scan)   -- what waits for its words
        ) y
      ORDER BY y.seq DESC LIMIT scan) x;
  END IF;
  IF tm THEN PERFORM public.core_timing_add('core_find.cands', extract(epoch FROM clock_timestamp() - t0) * 1000); t0 := clock_timestamp(); END IF;
  IF cn IS NULL THEN RETURN; END IF;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the filters, from the front, a block of the candidates at a time (2 x lim, at least 32, doubling), until lim match (else,
  -- every candidate was judged whatever lim was). Each filter judges one candidate on its own, so the first lim that pass are the ones
  -- one statement over them all answered. The where comes last and reads the record as b2_json does, parsed once; the straight cast is
  -- tried first, and where a record starts with { and is no jsonb the block runs again with b2_json itself on each (slow), as
  -- core_find_sorted does. node_end is read under core_owner's wall, as core_ended_at read it here
  blk := greatest(2 * least(lim, cardinality(cn)), 32);
  WHILE p <= cardinality(cn) AND cardinality(rid) < lim LOOP
    BEGIN
      SELECT array_agg(z.x ORDER BY z.i), array_agg(z.s ORDER BY z.i) INTO bx, bs FROM (
        SELECT k.x, k.s, k.i FROM (
          SELECT c.x, c.s, c.i, v.body, a.chg FROM unnest(cn[p:p + blk - 1], cs[p:p + blk - 1]) WITH ORDINALITY c(x, s, i), public.core_access(cn[p:p + blk - 1]) a, public.node v
           WHERE a.id = c.x AND v.id = c.x
             AND (inside IS NULL OR EXISTS (SELECT 1 FROM public.closure q WHERE q.node = c.x AND q.kind = 5 AND q.anc = inside))
             AND (held IS NULL OR EXISTS (SELECT 1 FROM public.link_grant g WHERE g.src = held AND g.dst = c.x
                                            AND (hk IS NULL OR g.kind = hk) AND (g.until IS NULL OR g.until > now())))
             AND (ended OR NOT EXISTS (SELECT 1 FROM public.node_end d WHERE d.node = c.x))          -- an ended node only with ended=1
          OFFSET 0) k
         WHERE cond IS NULL OR public.core_when_rec(CASE WHEN cardinality(fk) > 0 THEN public.core_rec_facts(
                 CASE WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.x, fk, k.chg, res)
                 WHEN slow THEN public.b2_json(k.body) WHEN left(ltrim(k.body), 1) = '{' THEN k.body::jsonb END, k.body, cond, now())
         ORDER BY k.i LIMIT lim - cardinality(rid)) z;
    EXCEPTION WHEN data_exception OR program_limit_exceeded THEN
      IF slow THEN RAISE; END IF;
      slow := true; CONTINUE;
    END;
    rid := rid || bx; rs := rs || bs; p := p + blk; blk := 2 * least(blk, cardinality(cn));
  END LOOP;
  IF tm THEN PERFORM public.core_timing_add('core_find.filter', extract(epoch FROM clock_timestamp() - t0) * 1000); END IF;
  RETURN QUERY SELECT u.x, u.s FROM unnest(rid, rs) u(x, s);
  IF coalesce(cardinality(rid), 0) < lim AND cardinality(cn) = scan THEN RETURN QUERY SELECT NULL::uuid, cs[scan]; END IF;
END$$;

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb) $$;

CREATE OR REPLACE FUNCTION core_setting_set(k text, v jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE was jsonb;
BEGIN
  IF NOT public.core_is_operator(public.core_caller()) THEN          -- a member of the operator's group
    RAISE EXCEPTION 'only the operator changes a core setting' USING ERRCODE = '42501';
  END IF;
  IF k = 'worker_on' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'worker_on is true or false' USING ERRCODE = '22023'; END IF;
  ELSIF k = 'broker_identity' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string'
           AND v #>> '{}' ~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$') THEN
      RAISE EXCEPTION 'broker_identity is an identity id or null' USING ERRCODE = '22023';
    END IF;
    IF v <> 'null'::jsonb AND NOT public.core_broker_ok((v #>> '{}')::uuid) THEN
      RAISE EXCEPTION 'the broker is never the operator, nor a member of the operator''s group or of a group that administers "all"'
        USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'own_hosts' THEN
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 16 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR length(x #>> '{}') > 253
            OR x #>> '{}' !~ '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'own_hosts is a list of at most 16 lowercase host names' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'operator_email' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'string' AND length(v #>> '{}') <= 254
           AND v #>> '{}' ~ '^[a-z0-9.!#$%&''*+/=?^_`{|}~-]{1,64}@[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?([.][a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$') THEN
      RAISE EXCEPTION 'operator_email is one lowercase address, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'runs_keep_days' THEN
    IF v <> 'null'::jsonb AND NOT (jsonb_typeof(v) = 'number' AND v #>> '{}' ~ '^[1-9][0-9]{0,3}$') THEN
      RAISE EXCEPTION 'runs_keep_days is a whole number of days from 1 to 9999, or null' USING ERRCODE = '22023';
    END IF;
  ELSIF k = 'write_rules_enforce' THEN                  -- write-rules-enforce: the classes whose declared rules decide, a list
    IF jsonb_typeof(v) IS DISTINCT FROM 'array' OR jsonb_array_length(v) > 6 OR EXISTS (SELECT 1 FROM jsonb_array_elements(v) x
         WHERE jsonb_typeof(x) <> 'string' OR x #>> '{}' NOT IN ('automation', 'task', 'elevated', 'connector', 'open', 'plain')) THEN
      RAISE EXCEPTION 'write_rules_enforce is a list of session classes' USING ERRCODE = '22023';
    END IF;
    -- write-brake (enforce-switch): each class once; a fenced class (open, connector) only once its lift rows are there, or
    -- enforcing it would drop its lifts (rules-lifts): open needs a see lift, connector a see lift and a filing lift; per kind, brain-api
    -- first asks core_write_missing_lifts with own_keys.KINDS (v_setting), this check stays the database's own floor
    IF (SELECT count(DISTINCT x #>> '{}') FROM jsonb_array_elements(v) x) <> jsonb_array_length(v) THEN
      RAISE EXCEPTION 'write_rules_enforce names each class once' USING ERRCODE = '22023';
    END IF;
    IF v ? 'open' AND NOT public.core_write_has_lift('open', 2, NULL) THEN
      RAISE EXCEPTION 'open is enforced only once its see lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF v ? 'connector' AND NOT (public.core_write_has_lift('connector', 2, NULL) AND public.core_write_has_lift('connector', 5, NULL)) THEN
      RAISE EXCEPTION 'connector is enforced only once its see and filing lift rows are landed' USING ERRCODE = '22023';
    END IF;
    IF public.core_operator_group() IS NOT NULL THEN
      RAISE EXCEPTION 'write_rules_enforce is changed by whoever runs the database, not by a session' USING ERRCODE = '42501';
    END IF;
  ELSE
    RAISE EXCEPTION 'no core setting %', k USING ERRCODE = '22023';
  END IF;
  INSERT INTO public.core_setting (key, value) VALUES (k, v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
END$$;

CREATE OR REPLACE FUNCTION core_erase_self(act_hash text) RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); t uuid[]; named uuid[]; n uuid; acts jsonb; nn bigint; nl bigint; nf bigint; nf2 bigint; r jsonb;
BEGIN
  IF me = '00000000-0000-0000-0000-000000000001'::uuid THEN RAISE EXCEPTION '"all" cannot be erased' USING ERRCODE = '42501'; END IF;
  IF me = public.core_operator() THEN
    RAISE EXCEPTION 'this brain''s operator cannot be erased: "all" keeps a live operator' USING ERRCODE = '23514'; END IF;
  -- locks first (taking them after reads could deadlock with another erase). SHARE ROW EXCLUSIVE, as ALTER TABLE ... DISABLE TRIGGER
  -- needs anyway: writers and other erases wait for it, readers do not and see the state before this transaction until it
  -- commits (ACCESS EXCLUSIVE stopped every read of fact and link in the brain)
  LOCK TABLE public.link, public.fact IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM public.node WHERE id = me) THEN RAISE EXCEPTION 'the caller is not a node' USING ERRCODE = '42501'; END IF;
  IF EXISTS (SELECT 1 FROM public.fact WHERE node = me AND source = 'erase' AND body->>'op' = 'erase') THEN
    RAISE EXCEPTION 'already erased' USING ERRCODE = '23514';
  END IF;

  t := public.core_erase_set(me);
  nn := cardinality(t);

  -- the receipt's audit list: acts by others on what is erased, without content
  SELECT coalesce(jsonb_agg(jsonb_build_object('by', f.by, 'op', coalesce(f.body->>'op', 'fact'), 'kind', f.body->'kind', 'at', f.at) ORDER BY f.at), '[]')
    INTO acts FROM (SELECT x.by, x.body, x.at FROM public.fact x WHERE x.node = ANY (t) OR x.node = me
                    UNION ALL SELECT r.by, r.said, coalesce(r.ended, r.at) FROM public.run r WHERE r.automation = ANY (t) AND r.said IS NOT NULL
                    UNION ALL SELECT k.by, k.body, k.at FROM public.run_kept k WHERE (k.node = ANY (t) OR k.node = me) AND k.body->>'kind' <> 'run') f
   WHERE f.by <> me;

  ALTER TABLE public.fact DISABLE TRIGGER fact_no_change;
  ALTER TABLE public.fact DISABLE TRIGGER fact_meter_i;     -- a sum written below is already in the counter
  ALTER TABLE public.link DISABLE TRIGGER link_last_change;
  ALTER TABLE public.link DISABLE TRIGGER link_rights;
  ALTER TABLE public.link DISABLE TRIGGER rules_land;       -- a landing is never taken back, but by the erase of one of its ends

  -- the nodes that go and are named as the writer of a row that stays: the text goes now, under a change right of the caller's that the
  -- delete of the links takes away again; the row itself is a tombstone
  named := ARRAY(SELECT x FROM unnest(t) x
                  WHERE EXISTS (SELECT 1 FROM public.node o WHERE o.by = x AND o.id <> ALL (t))
                     OR EXISTS (SELECT 1 FROM public.link l WHERE l.by = x AND l.src <> ALL (t || me) AND l.dst <> ALL (t || me))
                     OR EXISTS (SELECT 1 FROM public.fact f WHERE f.by = x AND f.node <> ALL (t || me)
                                AND (f.source = 'core' OR left(f.source, 5) = 'core:')));
  FOREACH n IN ARRAY named LOOP
    INSERT INTO public.link (src, dst, kind) VALUES (me, n, 3) ON CONFLICT (src, kind, dst) DO UPDATE SET until = NULL;
    UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = n;
  END LOOP;

  PERFORM set_config('core.sweep', '1', true);              -- no sweep yet: below, once a record's last change right is guarded again
  DELETE FROM public.link WHERE (src = ANY (t) OR dst = ANY (t) OR src = me OR dst = me) AND NOT (src = me AND dst = me AND kind = 3);
  GET DIAGNOSTICS nl = ROW_COUNT;
  IF NOT EXISTS (SELECT 1 FROM public.link WHERE src = me AND dst = me AND kind = 3 AND until IS NULL) THEN
    RAISE EXCEPTION 'the caller''s node has no lasting change on itself; erase refused' USING ERRCODE = '23514';
  END IF;
  PERFORM set_config('core.sweep', '', true);
  -- what the caller gave on others' records ends as when a right is lost, but never the last right to change one
  ALTER TABLE public.link ENABLE TRIGGER link_last_change;
  PERFORM public.core_sweep(me);
  -- the tombstone (node_edit checks the caller's own change and the revision; node_rec records the old body, deleted next)
  UPDATE public.node SET body = '{"kind":"Erased"}', rev = rev + 1 WHERE id = me;
  DELETE FROM public.fact WHERE node = ANY (t) OR node = me;
  GET DIAGNOSTICS nf = ROW_COUNT;
  -- What they wrote on records that stay. A limit is a rule of that record and stays (work/limits.sql). What they used stays counted, as one
  -- sum without the acts, so an erase frees no limit. Each such record says that facts were taken out, so that who keeps a copy reads it again.
  -- None of the three names the person: they stand in the name of "all".
  WITH gone AS (DELETE FROM public.fact f WHERE (f.by = me OR f.by = ANY (t)) AND f.source <> 'core' AND left(f.source, 5) <> 'core:'
                   AND NOT (f.body->>'meter' IS NOT NULL AND f.body ? 'limit') RETURNING f.node, f.body),
       used AS (INSERT INTO public.fact (node, body, source)
                SELECT g.node, jsonb_build_object('meter', g.body->>'meter', 'use', sum((g.body->>'use')::bigint)), 'meter' FROM gone g
                 WHERE g.body->>'meter' IS NOT NULL AND g.body->>'use' IS NOT NULL GROUP BY g.node, g.body->>'meter' HAVING sum((g.body->>'use')::bigint) <> 0),
       told AS (SELECT public.core_erased_rec(g.node, count(*)) AS facts FROM gone g GROUP BY g.node)
  SELECT coalesce(sum(t.facts), 0) INTO nf2 FROM told t;
  UPDATE public.fact SET by = '00000000-0000-0000-0000-000000000001'
   WHERE (by = me OR by = ANY (t)) AND (source = 'core:erase' OR (source NOT IN ('core', 'erase') AND left(source, 5) <> 'core:'))
     AND EXISTS (SELECT 1 FROM public.node WHERE id = '00000000-0000-0000-0000-000000000001');   -- a brain without "all" keeps the tombstone's id
  DELETE FROM public.search_idx WHERE node = ANY (t);
  DELETE FROM public.node_end WHERE node = ANY (t);     -- side tables keyed by node, as search_idx and meter
  DELETE FROM public.core_carry WHERE node = ANY (t);
  DELETE FROM public.meter WHERE node = ANY (t) OR node = me;
  DELETE FROM public.run_kept WHERE node = ANY (t);     -- an automation's runs, and what is kept of them (work/runs.sql)
  DELETE FROM public.run WHERE automation = ANY (t);
  DELETE FROM public.tool_session WHERE caller = me OR caller = ANY (t) OR open_node = ANY (t);   -- its sessions, and any with an erased node open
  -- what was in force on what goes; and at a place that stays, what a release put there and that goes now with its maker
  DELETE FROM public.landed WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.landed_kind WHERE scope = ANY (t) OR scope = me OR (setup = ANY (t) AND scope IN (SELECT p.id FROM public.core_place p));
  DELETE FROM public.core_declared_right WHERE (node = ANY (t) AND node <> ALL (named)) OR (holder = ANY (t) AND holder <> ALL (named));
  DELETE FROM public.core_declared_node WHERE node = ANY (t) AND node <> ALL (named);
  DELETE FROM public.node WHERE id = ANY (t) AND id <> ALL (named);

  PERFORM public.core_creator_pass(t || me);
  UPDATE public.core_creator SET holder = me WHERE holder = ANY (t);   -- a place no living person takes stays with the tombstone

  ALTER TABLE public.link ENABLE TRIGGER rules_land;
  ALTER TABLE public.link ENABLE TRIGGER link_rights;
  ALTER TABLE public.fact ENABLE TRIGGER fact_meter_i;
  ALTER TABLE public.fact ENABLE TRIGGER fact_no_change;

  r := jsonb_build_object('op', 'erase', 'hash', act_hash, 'nodes', nn, 'links', nl, 'facts', nf + nf2, 'acts_by_others', acts);
  INSERT INTO public.fact (node, body, source) VALUES (me, r, 'erase');
  INSERT INTO public.fact (node, body, source) SELECT x, jsonb_build_object('op', 'erase', 'hash', act_hash), 'erase' FROM unnest(named) x;   -- nobody acts as it again
  RETURN r;
END$$;
