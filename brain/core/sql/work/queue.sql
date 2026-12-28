-- The work queue. A queue is a node; an item is a node filed in it; its result is a fact (source `queue`) on the item, the one thing
-- the work leaves in the records. A lease is the work's own, held in queue_open while the item is open, and gone with its row.
--   claim     the first item with no result and no live lease, taken under a row lock: two workers never wait for or take the same one.
--             A lease past its time is no lease
--   done      only for the item's newest lease, still live, and only once: a worker whose lease ran out cannot finish it
--   renew     the claimer of a live lease moves its end, for work that takes longer than one lease
--   release   the claimer gives back an item it has not started: the item is claimable at once
--
-- A queue may be claimed in order: an item whose body has an "order" is then passed over while an earlier open item of the queue has the
-- same one, so what belongs together is done one after the other and the rest beside it.
--
-- queue_open holds the items of each queue that have no result, and the lease on each, so a claim costs what is open, not the queue's
-- history. Written only by the database. A done item stays in its queue; only this table forgets it.
-- Every write that can change an item's row waits on the item's node row, so an `in` link and a result written at the same moment never
-- miss each other. When a result goes (its writer was erased), the item returns to its queues.
SET ROLE core_owner;

CREATE TABLE queue_open (
  queue uuid NOT NULL,
  item  uuid NOT NULL,
  sched boolean NOT NULL DEFAULT false,   -- a schedule's item: claimed after every event's item, so a backlog of ticks holds nobody up
  seq   bigint,                           -- the item's node.seq: the order within a class
  ord   text,                             -- the item's own "order", its first 80 characters; NULL when it has none
  lease   uuid,                           -- the live lease, who holds it and until when; the same on every row of the item
  claimer uuid,
  until   timestamptz,
  PRIMARY KEY (queue, item)
);
CREATE INDEX queue_open_item ON queue_open (item);
CREATE INDEX queue_open_claim ON queue_open (queue, sched, seq, item);              -- claim walks this in order: no sort
CREATE INDEX queue_open_order ON queue_open (queue, ord, sched, seq) WHERE ord IS NOT NULL;
ALTER TABLE queue_open ENABLE ROW LEVEL SECURITY;    -- no policy: only the owner's functions read it
ALTER TABLE queue_open FORCE ROW LEVEL SECURITY;

-- The queues somebody has claimed from: only they have rows in queue_open. A Collection nobody claims from is a folder, and filing into it
-- writes nothing here. A row goes with its queue's record.
CREATE TABLE queue_claimed (
  queue uuid PRIMARY KEY REFERENCES node (id) ON DELETE CASCADE
);
ALTER TABLE queue_claimed ENABLE ROW LEVEL SECURITY;    -- no policy: only the owner's functions read it
ALTER TABLE queue_claimed FORCE ROW LEVEL SECURITY;

-- A queue's first claim: under the queue's row lock (FOR UPDATE, which waits for every filing into it that holds its KEY SHARE and holds
-- the next ones back), the queue is marked and its open items are made once; a second first claim finds the mark and makes nothing.
CREATE FUNCTION core_queue_first(q uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.queue_claimed c WHERE c.queue = q) THEN RETURN; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = q FOR UPDATE;
  IF EXISTS (SELECT 1 FROM public.queue_claimed c WHERE c.queue = q) THEN RETURN; END IF;   -- another first claim was first
  INSERT INTO public.queue_claimed (queue) VALUES (q) ON CONFLICT DO NOTHING;
  INSERT INTO public.queue_open (queue, item)
  SELECT k.dst, k.src FROM public.link k
   WHERE k.dst = q AND k.kind = 5 AND NOT public.core_item_done(k.src)
  ON CONFLICT DO NOTHING;
END$$;

-- ---- Claim, finish, give back
-- Whether the work is done: its result is there.
CREATE FUNCTION core_item_done(x uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;

-- The item's lease, who holds it and when it ends, and whether the work is done.
CREATE FUNCTION core_queue_state(item uuid) RETURNS TABLE (lease uuid, claimer uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT o.lease, o.claimer, o.until, public.core_item_done($1)
    FROM (SELECT 1) one LEFT JOIN LATERAL (SELECT q.lease, q.claimer, q.until FROM public.queue_open q WHERE q.item = $1 LIMIT 1) o ON true
$$;

-- Items made by an event first, then those of a schedule; each class in the core's order.
CREATE FUNCTION core_claim_next(queue uuid, seconds int, in_order boolean) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  PERFORM public.core_queue_first(queue);
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim_next.queue AND (o.until IS NULL OR o.until <= now())
     AND (NOT in_order OR o.ord IS NULL OR NOT EXISTS (SELECT 1 FROM public.queue_open e
          WHERE e.queue = o.queue AND e.ord = o.ord AND (e.sched, e.seq, e.item) < (o.sched, o.seq, o.item)))
   ORDER BY o.sched, o.seq, o.item LOOP
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    UPDATE public.queue_open o SET lease = l, claimer = me, until = u WHERE o.item = x;
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;

CREATE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_claim_next(queue, seconds, false)
$$;

-- The same, in order. An earlier item holds the later ones with its "order" for as long as it is open, also while another worker has it.
CREATE FUNCTION core_claim_in_order(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_claim_next(queue, seconds, true)
$$;

-- Holds the item still, and refuses unless `lease` is its newest, still live, and the caller's own. Anyone who sees the item can read a
-- lease's id, so knowing it proves nothing: the one who wrote it must be the caller.
CREATE FUNCTION core_queue_own(item uuid, lease uuid) RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done THEN RAISE EXCEPTION 'already done' USING ERRCODE = '23514'; END IF;
  IF st.lease IS DISTINCT FROM lease OR st.until <= clock_timestamp() OR st.claimer IS DISTINCT FROM public.core_caller() THEN
    RAISE EXCEPTION 'the lease is not the item''s live lease (it ran out or another worker holds it)' USING ERRCODE = '23514';
  END IF;
END$$;

CREATE FUNCTION core_done(item uuid, lease uuid, result jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_queue_own(item, lease);
  INSERT INTO public.fact (node, body, source) VALUES (item, jsonb_build_object('op', 'done', 'result', coalesce(result, '{}'::jsonb)), 'queue');
END$$;

-- From now on for so many seconds; never sooner than it ends already.
CREATE FUNCTION core_renew(item uuid, lease uuid, seconds int) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE u timestamptz;
BEGIN
  PERFORM public.core_queue_own(item, lease);
  UPDATE public.queue_open o SET until = greatest(o.until, clock_timestamp() + make_interval(secs => greatest(least(coalesce(seconds, 60), 3600), 1)))
   WHERE o.item = core_renew.item RETURNING o.until INTO u;
  RETURN u;
END$$;

CREATE FUNCTION core_release(item uuid, lease uuid) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE st record;
BEGIN
  IF NOT public.core_may_change(item) THEN RAISE EXCEPTION 'no such item' USING ERRCODE = '42501'; END IF;
  PERFORM 1 FROM public.node n WHERE n.id = item FOR NO KEY UPDATE;
  SELECT * INTO st FROM public.core_queue_state(item);
  IF st.done OR st.lease IS DISTINCT FROM core_release.lease OR st.until <= clock_timestamp() OR st.claimer IS DISTINCT FROM public.core_caller() THEN
    RETURN false;
  END IF;
  UPDATE public.queue_open o SET lease = NULL, claimer = NULL, until = NULL WHERE o.item = core_release.item;
  RETURN true;
END$$;

-- ---- Keeping queue_open
CREATE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.src FOR SHARE;
    PERFORM 1 FROM public.node n WHERE n.id = NEW.dst FOR KEY SHARE;   -- waits for a first claim of this queue (core_queue_first)
    IF NOT public.core_item_done(NEW.src) AND EXISTS (SELECT 1 FROM public.queue_claimed c WHERE c.queue = NEW.dst) THEN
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
    INSERT INTO public.queue_open (queue, item) SELECT k.dst, k.src FROM public.link k JOIN public.queue_claimed c ON c.queue = k.dst
     WHERE k.src = OLD.node AND k.kind = 5 ON CONFLICT DO NOTHING;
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
CREATE TRIGGER queue_open_class BEFORE INSERT ON queue_open FOR EACH ROW WHEN (NEW.seq IS NULL) EXECUTE FUNCTION queue_open_class();   -- the rebuild gives the class

-- ---- The register's pair (operating/made.sql). The rebuild runs with the door shut and the triggers off (the carry), so it writes each
-- row's class itself; every lease ends with it.
CREATE FUNCTION core_queue_open_rebuild() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
  DELETE FROM public.queue_open;
  -- one pass of the open filings against the done results (a function per row is never inlined: its SET search_path), and a body's
  -- class parsed only when its text names a trigger or an order
  INSERT INTO public.queue_open (queue, item, seq, sched, ord)
  SELECT k.dst, k.src, n.seq, strpos(n.body, '"trigger"') > 0 AND public.core_item_sched(n.body),
         CASE WHEN strpos(n.body, '"order"') > 0 THEN public.core_item_order(n.body) END
    FROM public.link k JOIN public.node n ON n.id = k.src JOIN public.queue_claimed c ON c.queue = k.dst
   WHERE k.kind = 5 AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done');
  GET DIAGNOSTICS n = ROW_COUNT; RETURN n;
END$$;

CREATE FUNCTION core_queue_open_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.queue_open o
    FULL JOIN (SELECT k.dst AS queue, k.src AS item FROM public.link k JOIN public.queue_claimed c ON c.queue = k.dst WHERE k.kind = 5
                 AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done')) r
      ON o.queue = r.queue AND o.item = r.item
   WHERE o.queue IS NULL OR r.queue IS NULL
$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION core_claim(uuid, int), core_claim_in_order(uuid, int), core_done(uuid, uuid, jsonb),
  core_renew(uuid, uuid, int), core_release(uuid, uuid) TO core_app;
