-- The work queue. A queue is a node; an item is a node filed in it; a lease and a result are facts (source `queue`) on the item, so the
-- change record holds the whole history.
--   claim     the first item with no result and no live lease, taken under a row lock: two workers never wait for or take the same one.
--             A lease past its time is no lease
--   done      only for the item's newest lease, still live, and only once: a worker whose lease ran out cannot finish it
--   renew     the claimer of a live lease moves its end, for work that takes longer than one lease
--   release   the claimer gives back an item it has not started: the item is claimable at once
--
-- A queue may be claimed in order: an item whose body has an "order" is then passed over while an earlier open item of the queue has the
-- same one, so what belongs together is done one after the other and the rest beside it.
--
-- queue_open holds the items of each queue that have no result, so a claim costs what is open, not the queue's history. Derived, written
-- only by the database. A done item stays in its queue; only this table forgets it.
-- Every write that can change an item's row waits on the item's node row, so an `in` link and a result written at the same moment never
-- miss each other. When a result goes (its writer was erased), the item returns to its queues.
SET ROLE core_owner;

CREATE TABLE queue_open (
  queue uuid NOT NULL,
  item  uuid NOT NULL,
  sched boolean NOT NULL DEFAULT false,   -- a schedule's item: claimed after every event's item, so a backlog of ticks holds nobody up
  seq   bigint,                           -- the item's node.seq: the order within a class; NULL until a claim classes an older row
  ord   text,                             -- the item's own "order", its first 80 characters; NULL when it has none
  renewed       uuid,                     -- the lease its claimer renewed, and until when: kept here and not in the change record, since a
  renewed_until timestamptz,              -- renewal says nothing about the work. Lost with the row: the lease then ends when its fact says
  PRIMARY KEY (queue, item)
);
CREATE INDEX queue_open_item ON queue_open (item);
CREATE INDEX queue_open_claim ON queue_open (queue, sched, seq, item);              -- claim walks this in order: no sort
CREATE INDEX queue_open_order ON queue_open (queue, ord, sched, seq) WHERE ord IS NOT NULL;
CREATE INDEX queue_open_unclassed ON queue_open (queue) WHERE seq IS NULL;
ALTER TABLE queue_open ENABLE ROW LEVEL SECURITY;    -- no policy: only the owner's functions read it
ALTER TABLE queue_open FORCE ROW LEVEL SECURITY;

-- ---- Claim, finish, give back
-- The newest lease, when it ends, and whether the work is done.
CREATE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.lease, greatest(l.until, (SELECT max(o.renewed_until) FROM public.queue_open o WHERE o.item = $1 AND o.renewed = l.lease)),
         EXISTS (SELECT 1 FROM public.fact f WHERE f.node = $1 AND f.source = 'queue' AND f.body->>'op' = 'done')
    FROM (SELECT 1) one LEFT JOIN LATERAL (
      SELECT (f.body->>'lease')::uuid AS lease, (f.body->>'until')::timestamptz AS until FROM public.fact f
       WHERE f.node = $1 AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1) l ON true
$$;

-- Items made by an event first, then those of a schedule; each class in the core's order.
CREATE FUNCTION core_claim_next(queue uuid, seconds int, in_order boolean) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  -- rows with no class yet: classed here, 500 a call, rows another claim holds skipped
  UPDATE public.queue_open o SET seq = n.seq, sched = public.core_item_sched(n.body) FROM public.node n
   WHERE n.id = o.item AND o.queue = core_claim_next.queue AND o.seq IS NULL
     AND o.item IN (SELECT c.item FROM public.queue_open c WHERE c.queue = core_claim_next.queue AND c.seq IS NULL LIMIT 500 FOR UPDATE SKIP LOCKED);
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim_next.queue
     AND (NOT in_order OR o.ord IS NULL OR NOT EXISTS (SELECT 1 FROM public.queue_open e
          WHERE e.queue = o.queue AND e.ord = o.ord AND (e.sched, e.seq, e.item) < (o.sched, o.seq, o.item)))
   ORDER BY o.sched, o.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

-- The worker of a version before the runs had a table asks here for what waits in worker:queue: core_run_back (work/runs.sql) puts it there.
CREATE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_back(queue);
  RETURN QUERY SELECT * FROM public.core_claim_next(queue, seconds, false);
END$$;

-- The same, in order. An earlier item holds the later ones with its "order" for as long as it is open, also while another worker has it.
CREATE FUNCTION core_claim_in_order(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_run_back(queue);
  RETURN QUERY SELECT * FROM public.core_claim_next(queue, seconds, true);
END$$;

-- Holds the item still, and refuses unless `lease` is its newest, still live, and the caller's own. Anyone who sees the item can read a
-- lease's id, so knowing it proves nothing: the one who wrote it must be the caller.
CREATE FUNCTION core_queue_own(item uuid, lease uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp()
     OR (SELECT f.by FROM public.fact f WHERE f.node = item AND f.source = 'queue' AND f.body->>'op' = 'lease' ORDER BY f.id DESC LIMIT 1)
        IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
END$$;

CREATE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_queue_own(item, lease);
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'lease', lease, 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;

-- From now on for so many seconds; never sooner than it ends already.
CREATE FUNCTION core_renew(item uuid, lease uuid, seconds int) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  PERFORM public.core_queue_own(item, lease);
  u := greatest(clock_timestamp() + make_interval(secs => greatest(least(coalesce(seconds, 60), 3600), 1)), (SELECT s.until FROM public.core_queue_state(item) s));
  UPDATE public.queue_open o SET renewed = core_renew.lease, renewed_until = u WHERE o.item = core_renew.item;
  RETURN u;
END$$;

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
  UPDATE public.queue_open o SET renewed = NULL, renewed_until = NULL WHERE o.item = core_release.item AND o.renewed IS NOT NULL;
  INSERT INTO public.fact (node, body, source)
  VALUES (core_release.item, jsonb_build_object('op', 'lease', 'lease', core_release.lease, 'until', clock_timestamp(), 'released', true), 'queue');
  RETURN true;
END$$;

-- ---- Keeping queue_open
CREATE FUNCTION core_item_done(x uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;

CREATE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
CREATE TRIGGER link_queue_open_i AFTER INSERT ON link FOR EACH ROW WHEN (NEW.kind = 5) EXECUTE FUNCTION queue_open_link();
CREATE TRIGGER link_queue_open_d AFTER DELETE ON link FOR EACH ROW WHEN (OLD.kind = 5) EXECUTE FUNCTION queue_open_link();

CREATE FUNCTION queue_open_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.node FOR NO KEY UPDATE;
    DELETE FROM public.queue_open WHERE item = NEW.node;
  ELSIF NOT public.core_item_done(OLD.node) THEN
    INSERT INTO public.queue_open (queue, item) SELECT k.dst, k.src FROM public.link k WHERE k.src = OLD.node AND k.kind = 5 ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_queue_open_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'queue' AND NEW.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();
CREATE TRIGGER fact_queue_open_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'queue' AND OLD.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();

-- The class of an item: whether a schedule made it, read from its body's top-level trigger: every/<seconds>/… or
-- daily/<time>/…. The text test comes first, so a body with no
-- "trigger" in it is never parsed.
CREATE FUNCTION core_item_sched(b text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(strpos(b, '"trigger"') > 0 AND left(public.b2_json(b)->>'trigger', 6) IN ('every/', 'daily/'), false)
$$;

CREATE FUNCTION core_item_order(b text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN strpos(b, '"order"') > 0 AND jsonb_typeof(public.b2_json(b)->'order') = 'string'
              THEN nullif(left(public.b2_json(b)->>'order', 80), '') END
$$;

CREATE FUNCTION queue_open_class() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s bigint;
BEGIN
  SELECT n.body, n.seq INTO b, s FROM public.node n WHERE n.id = NEW.item;
  NEW.seq := s; NEW.sched := public.core_item_sched(b); NEW.ord := public.core_item_order(b);
  RETURN NEW;
END$$;
CREATE TRIGGER queue_open_class BEFORE INSERT ON queue_open FOR EACH ROW EXECUTE FUNCTION queue_open_class();

-- ---- Upkeep
-- What queue_open must be, the difference, the count, the repair. For the owner. Never TRUNCATE: claims need it.
CREATE FUNCTION core_queue_open_rebuilt() RETURNS TABLE (queue uuid, item uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.dst, k.src FROM public.link k WHERE k.kind = 5
     AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done')
     AND NOT EXISTS (SELECT 1 FROM public.run r WHERE r.id = k.src)
$$;

CREATE FUNCTION core_queue_open_diff() RETURNS TABLE (queue uuid, item uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(o.queue, r.queue), coalesce(o.item, r.item), CASE WHEN o.queue IS NULL THEN 'missing' ELSE 'extra' END
  FROM public.queue_open o FULL JOIN public.core_queue_open_rebuilt() r ON o.queue = r.queue AND o.item = r.item
  WHERE o.queue IS NULL OR r.queue IS NULL
$$;

CREATE FUNCTION core_queue_open_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_queue_open_diff() $$;

-- The repair holds SHARE on queue_open: `in` writes and done facts wait for it (they write queue_open), reads do not. Rows changed.
CREATE FUNCTION core_queue_open_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.queue_open IN SHARE MODE;
  DROP TABLE IF EXISTS pg_temp.core_queue_open_rb;
  CREATE TEMP TABLE core_queue_open_rb ON COMMIT DROP AS SELECT * FROM public.core_queue_open_rebuilt();
  DELETE FROM public.queue_open o WHERE NOT EXISTS (SELECT 1 FROM pg_temp.core_queue_open_rb r WHERE r.queue = o.queue AND r.item = o.item);
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.queue_open (queue, item) SELECT * FROM pg_temp.core_queue_open_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.queue_open;
  RETURN a + b;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_claim(uuid, int), core_claim_in_order(uuid, int), core_done(uuid, uuid, jsonb),
  core_renew(uuid, uuid, int), core_release(uuid, uuid) TO core_app;
