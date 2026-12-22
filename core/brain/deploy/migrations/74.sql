-- deploy/migrations/74.sql · step 73 -> 74 (core/sql/73-claim-class.sql, 14 Dec 2026): the claim takes event items before schedule
-- items, from an index, **NODATA**. queue_open gains two derived columns, sched (the item's class: its parsed top-level trigger
-- starts with every/) and seq (its node.seq), filled by a new BEFORE INSERT trigger on every insert path; two indexes; core_claim
-- re-bodied (same signature, settings, owner and grants) to walk (queue, sched, seq, item) in order: event items first, then the
-- worker's schedule items, each by seq; no sort of the open items per claim. Why (14 Dec 2026 15:52Z): the worker ground hourly
-- for_each no-ops at 0.1-0.8 s each while a hook event from 15:39 waited behind them; the frontier ~56 minutes behind and growing.
-- NODATA: ADD COLUMN with a constant default and no rewrite (catalog only), CREATE INDEX (index pages, no row), functions and a
-- trigger; no row of any table is written. Rows open before the step keep (false, NULL): core_claim classes them lazily, at most
-- 500 rows of its queue a call, at claim time (derived values, as the trigger writes them; queue_open is rebuildable). The index
-- build holds SHARE on queue_open for its length (an `in` write waits; reads go on). compat_min 56: step-56 code on runs on it
-- unchanged (core_claim's signature and answers' shape are the same; no code reads queue_open). Undo: DROP TRIGGER queue_open_class
-- ON queue_open; DROP FUNCTION queue_open_class(), core_item_sched(text); DROP INDEX queue_open_claim, queue_open_unclassed;
-- ALTER TABLE queue_open DROP COLUMN sched, DROP COLUMN seq; the step-73 core_claim (core/sql/26-provenance.sql). Numbered 74 after
-- step 73 (tally groups, roll 72-10); the parked data step (the order index's one fill) moves to 75. core/tests/97_claim_order.py.
-- from_sql: bfb2df37f48627c3
-- compat_min: 56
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
