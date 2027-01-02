-- Events that outside services sent: a Fact with the source broker:<Connection>, written by the Broker's Account, {"kind": "hook", "event_id", …}.
-- Every other Fact stays as long as its Node. An event goes after its days (events_keep_days): it is a notice, and what was made of it is kept by itself.
SET ROLE core_owner;

-- ---- What others call

-- * Ends at most so many whose days are over, the oldest first; how many. One stays while somebody may still read it in the news, and while a run needs it.
CREATE FUNCTION core_end_events(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  DELETE FROM public.fact f WHERE (f.node, f.id) IN (
    SELECT o.node, o.id FROM public.fact o
     WHERE public.core_event_outlived(o)
     ORDER BY o.at LIMIT most FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- * Is this an event whose days were over so long ago, and which nobody needs: what the upkeep ends, and what the report says is late. No SET: so PostgreSQL puts it into the
-- question that asks, and finds the events by their index.
CREATE FUNCTION core_event_outlived(f public.fact, ago interval DEFAULT '0') RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT left(($1).source, 7) = 'broker:' AND ($1).body->>'kind' = 'hook' AND ($1).by = public.core_broker_account()
     AND ($1).at < least(public.core_kept_since('events_keep_days'), public.core_read_since()) - $2 AND NOT public.core_event_held(($1).id) $$;

-- ---- What only this file uses

-- Does a run need it: it waits, or it failed and was not put aside.
CREATE FUNCTION core_event_held(event bigint) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.run r WHERE r.body->'input' ? 'event' AND r.body->'input'->'event' = to_jsonb(core_event_held.event) AND public.core_run_keeps_event(r)) $$;

-- No Fact is changed or taken out (access/guard.sql), and an event only so: an erase takes it, or its days are over.
CREATE FUNCTION core_guard_event() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_marked('erase') THEN RETURN coalesce(NEW, OLD); END IF;
  IF TG_OP = 'DELETE' AND OLD.at < public.core_kept_since('events_keep_days') THEN RETURN OLD; END IF;
  RAISE EXCEPTION 'a Fact stays as it was written' USING ERRCODE = '23514';
END$$;
CREATE TRIGGER c_event_ends BEFORE UPDATE OR DELETE ON fact FOR EACH ROW WHEN (core_outside_event(OLD.source, OLD.body)) EXECUTE FUNCTION core_guard_event();
