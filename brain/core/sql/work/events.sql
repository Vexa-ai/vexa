-- What comes in from outside services, and where each item of a queue stands, in tables of their own. Both are written beside the facts
-- that say the same thing, by triggers on fact, so every writer of today fills them; nothing reads them yet, and the facts stay the truth.
--   event_in    one row for each outside event (a hook fact: source broker:<connection>, body kind "hook"), one per connection and
--               event id: an event delivered again finds its row. Let go after events_keep_days, a core setting; unset, every event is kept
--   queue_item  an item's newest lease and its result. A lease is written over, never kept. No term: a done row ends with its item
--
-- Only hook facts the brain's connections identity wrote count, once it knows one (core_rule_connections): nobody else can take an
-- event's row by its id. A row lives no longer than the fact it was copied from: a deleted fact takes its row with it, and an item's row
-- is read again. A second fact of the same event on another record then has no row until the check finds it and the repair adds it.
-- The fill copies what was written before these tables, a batch of records at a time, beside the work (core_events_fill_more). Its place
-- is the core setting events_fill, {"after": the last record copied}, made by its first call; {"done": true} when it is over.
-- Each table has the four functions of a made table: what it must be, the difference, its count, and the repair.
SET ROLE core_owner;

CREATE TABLE event_in (
  id         bigint PRIMARY KEY,                -- the hook fact's id
  node       uuid   NOT NULL,
  connection text   NOT NULL,
  event_id   text   NOT NULL,
  by         uuid   NOT NULL,
  body       jsonb  NOT NULL,
  at         timestamptz NOT NULL,
  UNIQUE (connection, event_id)
);
CREATE INDEX event_in_node ON event_in (node, id);
CREATE INDEX event_in_at ON event_in (at);
ALTER TABLE event_in ENABLE ROW LEVEL SECURITY;    -- no policy: only the owner's functions read it
ALTER TABLE event_in FORCE ROW LEVEL SECURITY;

CREATE TABLE queue_item (
  item     uuid PRIMARY KEY,
  lease_id bigint, lease uuid, until timestamptz, claimer uuid,      -- the newest lease fact
  done_id  bigint, done_by uuid, done_at timestamptz, result jsonb    -- the first done fact
);
CREATE INDEX queue_item_done ON queue_item (done_at) WHERE done_id IS NOT NULL;
ALTER TABLE queue_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE queue_item FORCE ROW LEVEL SECURITY;

-- ---- What the rows must be, read from the facts
CREATE FUNCTION core_is_hook(source text, body jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT left(source, 7) = 'broker:' AND body->>'kind' = 'hook' AND length(body->>'event_id') BETWEEN 1 AND 1024
$$;

-- Whether a hook fact by this writer counts: the connections identity's, or anybody's while the brain knows none.
CREATE FUNCTION core_event_writer(writer uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(writer = public.core_rule_connections(), true)
$$;

-- Events at or after this time are kept: events_keep_days before now, or NULL while it is unset.
CREATE FUNCTION core_events_since() RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT now() - make_interval(days => (s.value #>> '{}')::int) FROM public.core_setting s
   WHERE s.key = 'events_keep_days' AND jsonb_typeof(s.value) = 'number'
$$;

-- The first fact of each event kept, for the records in `nodes` (all of them when NULL).
CREATE FUNCTION core_event_in_of(nodes uuid[]) RETURNS SETOF event_in LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT DISTINCT ON (substr(f.source, 8), f.body->>'event_id') f.id, f.node, substr(f.source, 8), f.body->>'event_id', f.by, f.body, f.at
    FROM public.fact f, (SELECT public.core_events_since() AS since, public.core_rule_connections() AS b) k
   WHERE (nodes IS NULL OR f.node = ANY (nodes)) AND public.core_is_hook(f.source, f.body)
     AND (k.b IS NULL OR f.by = k.b) AND (k.since IS NULL OR f.at >= k.since)
   ORDER BY substr(f.source, 8), f.body->>'event_id', f.id
$$;

CREATE FUNCTION core_queue_item_of(nodes uuid[]) RETURNS SETOF queue_item LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.node, l.id, (l.body->>'lease')::uuid, (l.body->>'until')::timestamptz, l.by, d.id, d.by, d.at, d.body->'result'
    FROM (SELECT DISTINCT f.node FROM public.fact f
           WHERE (nodes IS NULL OR f.node = ANY (nodes)) AND f.source = 'queue' AND f.body->>'op' IN ('lease', 'done')) x
    LEFT JOIN LATERAL (SELECT f.id, f.body, f.by FROM public.fact f WHERE f.node = x.node AND f.source = 'queue' AND f.body->>'op' = 'lease'
                        ORDER BY f.id DESC LIMIT 1) l ON true
    LEFT JOIN LATERAL (SELECT f.id, f.body, f.by, f.at FROM public.fact f WHERE f.node = x.node AND f.source = 'queue' AND f.body->>'op' = 'done'
                        ORDER BY f.id LIMIT 1) d ON true
$$;

-- ---- Written with the facts
CREATE FUNCTION events_fact() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF public.core_is_hook(OLD.source, OLD.body) THEN
      DELETE FROM public.event_in WHERE id = OLD.id;
    ELSIF OLD.source = 'queue' AND OLD.body->>'op' IN ('lease', 'done') THEN
      DELETE FROM public.queue_item WHERE item = OLD.node;
      INSERT INTO public.queue_item SELECT * FROM public.core_queue_item_of(ARRAY[OLD.node]) ON CONFLICT DO NOTHING;
    END IF;
  ELSIF public.core_is_hook(NEW.source, NEW.body) THEN
    IF NOT public.core_event_writer(NEW."by") THEN RETURN NULL; END IF;
    INSERT INTO public.event_in VALUES (NEW.id, NEW.node, substr(NEW.source, 8), NEW.body->>'event_id', NEW."by", NEW.body, NEW.at)
    ON CONFLICT (connection, event_id) DO NOTHING;
  ELSIF NEW.source = 'queue' AND NEW.body->>'op' = 'lease' THEN
    INSERT INTO public.queue_item (item, lease_id, lease, until, claimer)
    VALUES (NEW.node, NEW.id, (NEW.body->>'lease')::uuid, (NEW.body->>'until')::timestamptz, NEW."by")
    ON CONFLICT (item) DO UPDATE SET lease_id = EXCLUDED.lease_id, lease = EXCLUDED.lease, until = EXCLUDED.until, claimer = EXCLUDED.claimer
     WHERE queue_item.lease_id IS NULL OR queue_item.lease_id < EXCLUDED.lease_id;
  ELSIF NEW.source = 'queue' AND NEW.body->>'op' = 'done' THEN
    INSERT INTO public.queue_item (item, done_id, done_by, done_at, result) VALUES (NEW.node, NEW.id, NEW."by", NEW.at, NEW.body->'result')
    ON CONFLICT (item) DO UPDATE SET done_id = EXCLUDED.done_id, done_by = EXCLUDED.done_by, done_at = EXCLUDED.done_at, result = EXCLUDED.result
     WHERE queue_item.done_id IS NULL OR queue_item.done_id > EXCLUDED.done_id;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER fact_events_i AFTER INSERT ON fact FOR EACH ROW
  WHEN ((left(NEW.source, 7) = 'broker:' AND NEW.body->>'kind' = 'hook') OR (NEW.source = 'queue' AND NEW.body->>'op' IN ('lease', 'done')))
  EXECUTE FUNCTION events_fact();
CREATE TRIGGER fact_events_d AFTER DELETE ON fact FOR EACH ROW
  WHEN ((left(OLD.source, 7) = 'broker:' AND OLD.body->>'kind' = 'hook') OR (OLD.source = 'queue' AND OLD.body->>'op' IN ('lease', 'done')))
  EXECUTE FUNCTION events_fact();

-- A record that goes takes its rows with it (its facts went before it; this holds for a row the fill copied meanwhile).
CREATE FUNCTION events_node_gone() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  DELETE FROM public.event_in WHERE node = OLD.id;
  DELETE FROM public.queue_item WHERE item = OLD.id;
  RETURN NULL;
END$$;
CREATE TRIGGER node_events_d AFTER DELETE ON node FOR EACH ROW EXECUTE FUNCTION events_node_gone();

-- ---- The fill and the term: the worker's, or an operator's
CREATE FUNCTION core_events_may() RETURNS void LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() AND NOT public.core_is_operator(public.core_caller()) THEN
    RAISE EXCEPTION 'outside events and queue items are kept by the worker' USING ERRCODE = '42501';
  END IF;
END$$;

-- Copies the events and items of the next records, 1,000 at a time, for about ms milliseconds -> rows copied. Rows written meanwhile by
-- the triggers are newer and stay.
CREATE FUNCTION core_events_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; ids uuid[]; a uuid;
BEGIN
  PERFORM public.core_events_may();
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  INSERT INTO public.core_setting (key, value) VALUES ('events_fill', '{"after": null}') ON CONFLICT (key) DO NOTHING;
  SELECT (s.value->>'after')::uuid INTO a FROM public.core_setting s
   WHERE s.key = 'events_fill' AND s.value->>'done' IS DISTINCT FROM 'true' FOR UPDATE SKIP LOCKED;
  IF NOT FOUND THEN RETURN 0; END IF;
  LOOP
    SELECT array_agg(n.id ORDER BY n.id) INTO ids FROM (SELECT n.id FROM public.node n WHERE a IS NULL OR n.id > a ORDER BY n.id LIMIT 1000
                                                     FOR KEY SHARE) n;   -- an erase of one of them waits: no row of a gone record
    IF ids IS NULL THEN UPDATE public.core_setting SET value = '{"done": true}' WHERE key = 'events_fill'; RETURN c; END IF;
    INSERT INTO public.event_in SELECT * FROM public.core_event_in_of(ids) ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    INSERT INTO public.queue_item SELECT * FROM public.core_queue_item_of(ids) ON CONFLICT DO NOTHING;
    GET DIAGNOSTICS i = ROW_COUNT; c := c + i;
    a := ids[array_length(ids, 1)];
    UPDATE public.core_setting SET value = jsonb_build_object('after', a) WHERE key = 'events_fill';
    EXIT WHEN clock_timestamp() - t0 > make_interval(secs => greatest(ms, 0) / 1000);
  END LOOP;
  RETURN c;
END$$;

-- Lets go of at most lim events older than events_keep_days -> how many. Unset, nothing goes.
CREATE FUNCTION core_events_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE d jsonb; n int;
BEGIN
  PERFORM public.core_events_may();
  SELECT s.value INTO d FROM public.core_setting s WHERE s.key = 'events_keep_days';
  IF d IS NULL OR jsonb_typeof(d) <> 'number' THEN RETURN 0; END IF;
  DELETE FROM public.event_in e WHERE e.id IN (
    SELECT o.id FROM public.event_in o WHERE o.at < now() - make_interval(days => (d #>> '{}')::int)
     ORDER BY o.at LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- ---- Upkeep: what each table must be, the difference, the count, the repair. For the owner. What the fill has not reached yet is not
-- asked for (rows the triggers wrote there are let be); events past their term are let go on purpose and are not missing, and of the
-- facts of one event the first one within the term is the one asked for.
CREATE FUNCTION core_events_filled(n uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value->>'done' = 'true' OR coalesce(n <= (s.value->>'after')::uuid, false) FROM public.core_setting s WHERE s.key = 'events_fill'), false)
$$;

CREATE FUNCTION core_event_in_rebuilt() RETURNS SETOF event_in LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT e.* FROM public.core_event_in_of(NULL) e WHERE public.core_events_filled(e.node)
$$;

CREATE FUNCTION core_event_in_diff() RETURNS TABLE (connection text, event_id text, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.connection, o.connection), coalesce(r.event_id, o.event_id),
         CASE WHEN o.id IS NULL THEN 'missing' WHEN r.id IS NULL THEN 'extra' ELSE 'differs' END
    FROM public.event_in o FULL JOIN public.core_event_in_rebuilt() r ON r.connection = o.connection AND r.event_id = o.event_id
   WHERE (o.id IS NULL OR r.id IS NULL OR (r.*) IS DISTINCT FROM (o.*)) AND public.core_events_filled(coalesce(r.node, o.node))
$$;

CREATE FUNCTION core_event_in_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_event_in_diff() $$;

CREATE FUNCTION core_event_in_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.event_in IN SHARE MODE;    -- hook writes wait for it, reads do not
  CREATE TEMP TABLE core_event_in_rb ON COMMIT DROP AS SELECT * FROM public.core_event_in_rebuilt();
  DELETE FROM public.event_in o WHERE public.core_events_filled(o.node) AND NOT EXISTS (SELECT 1 FROM pg_temp.core_event_in_rb r WHERE (r.*) = (o.*));
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.event_in SELECT * FROM pg_temp.core_event_in_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  RETURN a + b;
END$$;

CREATE FUNCTION core_queue_item_rebuilt() RETURNS SETOF queue_item LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM public.core_queue_item_of(NULL) q WHERE public.core_events_filled(q.item)
$$;

CREATE FUNCTION core_queue_item_diff() RETURNS TABLE (item uuid, what text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.item, o.item), CASE WHEN o.item IS NULL THEN 'missing' WHEN r.item IS NULL THEN 'extra' ELSE 'differs' END
    FROM public.queue_item o FULL JOIN public.core_queue_item_rebuilt() r ON r.item = o.item
   WHERE (o.item IS NULL OR r.item IS NULL OR (r.*) IS DISTINCT FROM (o.*)) AND public.core_events_filled(coalesce(r.item, o.item))
$$;

CREATE FUNCTION core_queue_item_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT count(*) FROM public.core_queue_item_diff() $$;

CREATE FUNCTION core_queue_item_repair() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE a bigint; b bigint;
BEGIN
  LOCK TABLE public.queue_item IN SHARE MODE;
  CREATE TEMP TABLE core_queue_item_rb ON COMMIT DROP AS SELECT * FROM public.core_queue_item_rebuilt();
  DELETE FROM public.queue_item o WHERE public.core_events_filled(o.item) AND NOT EXISTS (SELECT 1 FROM pg_temp.core_queue_item_rb r WHERE (r.*) IS NOT DISTINCT FROM (o.*));
  GET DIAGNOSTICS a = ROW_COUNT;
  INSERT INTO public.queue_item SELECT * FROM pg_temp.core_queue_item_rb ON CONFLICT DO NOTHING;
  GET DIAGNOSTICS b = ROW_COUNT;
  RETURN a + b;
END$$;

-- ---- What the readers will ask, once they move here: an item's state as core_queue_state gives it, and whether an event came already
CREATE FUNCTION core_queue_item_state(item uuid) RETURNS TABLE (lease uuid, until timestamptz, done boolean)
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.lease, greatest(q.until, (SELECT max(o.renewed_until) FROM public.queue_open o WHERE o.item = $1 AND o.renewed = q.lease)),
         coalesce(q.done_id IS NOT NULL, false)
    FROM (SELECT 1) one LEFT JOIN public.queue_item q ON q.item = $1
$$;

CREATE FUNCTION core_event_seen(connection text, event_id text) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.event_in e WHERE e.connection = $1 AND e.event_id = $2)
$$;

GRANT EXECUTE ON FUNCTION core_events_fill_more(numeric), core_events_end(int) TO core_app;
