-- deploy/migrations/9.sql · step 8 -> 9 (A18): claim reads an index of open items instead of every item of the queue.
--   core/sql/22-queue-open.sql: table queue_open (derived, owner-only, walls on with no policy), its upkeep triggers on link
--     (kind 5) and fact (source queue, op done), and core_queue_open_{rebuilt,diff,check,repair} (verify runs the check).
--   core/sql/16-queue.sql core_claim: walks queue_open; same signature, same behaviour (CREATE OR REPLACE keeps owner and grants).
--   Filled here from link and fact under SHARE locks on both (writes wait for the fill; reads do not). Additive: code of step 1
--   on runs on it (compat_min 1). File number 22 stays: 21-b2-rules.sql lands later as its own step.
-- from_sql: 9ec243abfbf611c8
-- compat_min: 1
SET ROLE core_owner;
LOCK TABLE public.link, public.fact IN SHARE MODE;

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

INSERT INTO queue_open SELECT * FROM core_queue_open_rebuilt() ON CONFLICT DO NOTHING;
ANALYZE queue_open;

CREATE OR REPLACE FUNCTION core_claim(queue uuid, seconds int) RETURNS TABLE (item uuid, lease uuid, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me uuid := public.core_caller(); s int := greatest(least(coalesce(seconds, 60), 3600), 1); x uuid; st record; l uuid; u timestamptz;
BEGIN
  IF NOT public.core_may_see(queue) THEN RAISE EXCEPTION 'no such queue' USING ERRCODE = '42501'; END IF;
  FOR x IN SELECT o.item FROM public.queue_open o WHERE o.queue = core_claim.queue ORDER BY o.item LOOP   -- open items only (22, A18)
    CONTINUE WHEN NOT public.core_may_change(x);
    PERFORM 1 FROM public.node n WHERE n.id = x FOR NO KEY UPDATE SKIP LOCKED;
    CONTINUE WHEN NOT FOUND;                                   -- another worker holds it right now
    SELECT * INTO st FROM public.core_queue_state(x);
    IF st.done OR (st.until IS NOT NULL AND st.until > now()) THEN CONTINUE; END IF;
    l := public.core_new_id(); u := clock_timestamp() + make_interval(secs => s);
    INSERT INTO public.fact (node, body, source) VALUES (x, jsonb_build_object('op', 'lease', 'lease', l, 'until', u), 'queue');
    item := x; lease := l; until := u; RETURN NEXT; RETURN;
  END LOOP;
END$$;
RESET ROLE;
