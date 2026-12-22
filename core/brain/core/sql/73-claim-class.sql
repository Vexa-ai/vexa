-- core/sql/73-claim-class.sql · the claim takes event items before schedule items, from an index (schema step 74, worker-priority,
-- 14 Dec 2026). Why: the worker ground hourly for_each no-ops at 0.1-0.8 s each, claimed in seq order ahead of the events queued
-- after them; a hook event from 15:39 waited behind them, the frontier ~56 minutes behind and growing.
-- queue_open (22) gains two derived columns, written when its row is written and never by an application role:
--   sched  the item's class: true when the item's body, parsed, has a top-level "trigger" that starts with every/ (the worker's
--          every and for_each slot items, their retries, agains and nexts); anything else (an event's item, a body that is no JSON
--          object or has no trigger, a trigger nested inside an event's input) is false, the first class;
--   seq    the item's node.seq when its row was written: the order within a class, as core_claim's order before (nn.seq).
-- A BEFORE INSERT trigger fills both on every insert path (the `in` link trigger, a done fact removed, the repair), so no
-- function of 22 changes. Rows made before this step hold the defaults (false, NULL): core_claim classes them lazily, up to
-- CLASS_BATCH rows of its queue a call (the same derived values the trigger writes; queue_open is rebuildable, never content).
-- core_claim walks the index (queue, sched, seq, item) in its order: no sort of the queue's open items, the first claimable row ends
-- the walk. An unclassed row (seq NULL) sorts after the classed rows of its class until a claim classes it.
SET ROLE core_owner;

ALTER TABLE queue_open ADD COLUMN sched boolean NOT NULL DEFAULT false, ADD COLUMN seq bigint;
CREATE INDEX queue_open_claim ON queue_open (queue, sched, seq, item);
CREATE INDEX queue_open_unclassed ON queue_open (queue) WHERE seq IS NULL;

-- the class of a body: its top-level trigger, parsed (b2_json: a body that is no JSON object is NULL); the strpos test first, so a
-- body with no "trigger" text at all is never parsed
CREATE FUNCTION core_item_sched(b text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(strpos(b, '"trigger"') > 0 AND left(public.b2_json(b)->>'trigger', 6) = 'every/', false)
$$;

CREATE FUNCTION queue_open_class() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE b text; s bigint;
BEGIN
  SELECT n.body, n.seq INTO b, s FROM public.node n WHERE n.id = NEW.item;
  NEW.seq := s; NEW.sched := public.core_item_sched(b);
  RETURN NEW;
END$$;
CREATE TRIGGER queue_open_class BEFORE INSERT ON queue_open FOR EACH ROW EXECUTE FUNCTION queue_open_class();
REVOKE EXECUTE ON FUNCTION core_item_sched(text), queue_open_class() FROM PUBLIC;

-- F2 + worker-priority: open items in two classes, each in the core's order (seq), never by id; the walk is the index's own order
CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  -- rows written before step 74: classed here, CLASS_BATCH (500) a call, rows another claim holds skipped
  UPDATE public.queue_open o SET seq = n.seq, sched = public.core_item_sched(n.body) FROM public.node n
   WHERE n.id = o.item AND o.queue = core_claim.queue AND o.seq IS NULL
     AND o.item IN (SELECT c.item FROM public.queue_open c WHERE c.queue = core_claim.queue AND c.seq IS NULL LIMIT 500 FOR UPDATE SKIP LOCKED);
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim.queue ORDER BY o.sched, o.seq, o.item LOOP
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
