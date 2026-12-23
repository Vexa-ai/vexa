-- core/sql/22-queue-open.sql · queue_open: the items of each queue that have no result yet. Derived, written only by the database,
-- rebuildable from link and fact. core_claim (16) walks it instead of every `in` link of the queue, so a claim costs in open
-- items, not in the queue's history (A18: ~0.8 s a claim at 4,005 items, 1,511 s to drain 10,000 with 12 workers).
-- A row (queue, item) is an `in` link item -> queue (kind 5) whose item has no `queue` fact {op: done}. Leases are not copied:
-- claim still reads the item's state from its facts under the row lock, so the table only has to hold every open item; it is kept
-- exact anyway (core_queue_open_check counts rows missing and rows extra).
-- "done" and where a done item lives are unchanged: the item stays `in` its queue; only this index forgets it.
-- Exact under concurrency: every write that can change a row's truth for an item serialises on that item's node row.
--   core_done holds FOR NO KEY UPDATE on the item; the done trigger takes it too (a hand-written done fact, the known gap of 16);
--   the `in` trigger takes FOR SHARE on the item, which waits for a done in flight and then reads it (read committed: a new
--   snapshot per statement). So an `in` link and a done on the same item, at the same moment, never both miss each other.
-- A done fact removed (erase of its writer: 13 deletes the facts the erased person wrote) gives the item back to its queues
-- when no other done fact remains.
-- Cost (A18 condition 1, spikes/a18-claim-history/cost.json; stand, postgres:16 capped 2 CPUs/2 GB, brain-api on the host, shared
-- host; the real disk not measured): every ordinary `in` write pays it, the core cannot tell a queue from a collection:
-- p50 1.084x not durable, 1.033x durable (one /v1/batch: node + `in` link). An `in` write now waits for an open edit of its source
-- node (the FOR SHARE below). Kept in reserve: mark a node as a queue at its first claim and keep the open list only for those,
-- so ordinary collections pay nothing; taken up when the cost on ordinary writes is seen on the real disk or in production counters.
SET ROLE core_owner;

CREATE TABLE queue_open (
  queue uuid NOT NULL,
  item  uuid NOT NULL,
  PRIMARY KEY (queue, item)
);
CREATE INDEX queue_open_item ON queue_open (item);
-- Nobody but the owner reads or writes it: no grant to the application, and the walls are on with no policy.
ALTER TABLE queue_open ENABLE ROW LEVEL SECURITY; ALTER TABLE queue_open FORCE ROW LEVEL SECURITY;

CREATE FUNCTION core_item_done(x uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = x AND f.source = 'queue' AND f.body->>'op' = 'done')
$$;
-- step 93 (speed): core_item_done's probe, answered from this partial index (its predicate is the function's own text, so the
-- index is chosen for it); before, every fact of the node was read and filtered (~96 ms per `in` link measured)
CREATE INDEX fact_queue_done ON public.fact (node) WHERE source = 'queue' AND (body->>'op') = 'done';

CREATE FUNCTION queue_open_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM 1 FROM public.node n WHERE n.id = NEW.src FOR SHARE;
    IF NOT public.core_item_done(NEW.src) THEN
      INSERT INTO public.queue_open VALUES (NEW.dst, NEW.src) ON CONFLICT DO NOTHING;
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
    INSERT INTO public.queue_open SELECT k.dst, k.src FROM public.link k WHERE k.src = OLD.node AND k.kind = 5 ON CONFLICT DO NOTHING;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_queue_open_i AFTER INSERT ON fact FOR EACH ROW WHEN (NEW.source = 'queue' AND NEW.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();
CREATE TRIGGER fact_queue_open_d AFTER DELETE ON fact FOR EACH ROW WHEN (OLD.source = 'queue' AND OLD.body->>'op' = 'done') EXECUTE FUNCTION queue_open_fact();

-- Upkeep, for the owner, like cgrant's (11): what it must be, the difference, the count, the repair. Never TRUNCATE.
CREATE FUNCTION core_queue_open_rebuilt() RETURNS TABLE (queue uuid, item uuid) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT k.dst, k.src FROM public.link k WHERE k.kind = 5
     AND NOT EXISTS (SELECT 1 FROM public.fact f WHERE f.node = k.src AND f.source = 'queue' AND f.body->>'op' = 'done')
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
  INSERT INTO public.queue_open SELECT * FROM pg_temp.core_queue_open_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  ANALYZE public.queue_open;
  RETURN a + b;
END$$;
