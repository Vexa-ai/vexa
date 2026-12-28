-- Events from outside services end after their term. They live in the facts only: a hook fact (source broker:<connection>, body kind
-- "hook") written by the brain's connections identity. events_keep_days after it came (operating/settings.sql; null: all are kept):
--   an event no record names as its source goes, fact and all;
--   an event some record names as its source keeps its head (what: kind and event id; when: at; from whom: source and by) and loses
--   its body, so the record can still say where it came from, and the same event delivered again is still known (fact_once).
-- A record names an event as its source when a fact written for it by an automation's step carries body.cause.event = the event's id
-- (records/fact-guards.sql, fact_cause). Index fact_cause_event answers that per event, so the end reads only the events it ends.
-- A hook written by anyone but the connections identity is no notice from a service and never ends; nor does any other fact.
SET ROLE core_owner;

CREATE INDEX fact_event_at ON fact (by, at)                                                 -- the connections identity's whole events, oldest first
  WHERE left(source, 7) = 'broker:' AND body->>'kind' = 'hook' AND NOT body ? 'ended';
CREATE INDEX fact_cause_event ON fact ((body->'cause'->'event')) WHERE body->'cause' ? 'event';   -- who names an event as its source

-- Events at or after this time are kept whole: events_keep_days before now, or NULL when every event is kept.
CREATE FUNCTION core_events_since() RETURNS timestamptz LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT now() - make_interval(days => public.core_keep_days('events_keep_days'))
$$;

-- What an event keeps once its term is over and a record names it.
CREATE FUNCTION core_event_head(body jsonb) RETURNS jsonb LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_build_object('kind', 'hook', 'event_id', body->'event_id', 'ended', true)
$$;

-- Ends at most lim events past their term, the oldest first -> how many. Null term, or no connections identity known: none.
-- An event stays whole while the stream has not passed it by an hour, so that nothing unread goes; while a run it started waits, runs, or
-- failed and nobody settled it (core_event_held, work/runs.sql). The report counts
-- the held ones by source, and those no automation took by themselves (operating/report.sql). A sender that delivers an ended, unnamed
-- event again is not recognised.
CREATE FUNCTION core_events_end(lim int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE term timestamptz := public.core_events_since(); conn uuid := public.core_rule_connections(); n int;
BEGIN
  PERFORM public.core_work_keeper('outside events');
  IF term IS NULL OR conn IS NULL THEN RETURN 0; END IF;
  term := least(term, public.core_stream_oldest());
  WITH due AS MATERIALIZED (
    SELECT o.node, o.id, EXISTS (SELECT 1 FROM public.fact c WHERE c.body->'cause' ? 'event' AND c.body->'cause'->'event' = to_jsonb(o.id)) AS named
      FROM public.fact o
     WHERE left(o.source, 7) = 'broker:' AND o.body->>'kind' = 'hook' AND NOT o.body ? 'ended' AND o.at < term AND o.by = conn
       AND NOT public.core_event_held(o.id)
     ORDER BY o.at LIMIT least(greatest(coalesce(lim, 0), 0), 1000) FOR UPDATE SKIP LOCKED),
  kept AS (UPDATE public.fact f SET body = public.core_event_head(f.body) FROM due d WHERE d.named AND f.node = d.node AND f.id = d.id RETURNING 1),
  gone AS (DELETE FROM public.fact f USING due d WHERE NOT d.named AND f.node = d.node AND f.id = d.id RETURNING 1)
  SELECT (SELECT count(*) FROM kept) + (SELECT count(*) FROM gone) INTO n;
  RETURN n;
END$$;

GRANT EXECUTE ON FUNCTION core_events_end(int) TO core_app;
