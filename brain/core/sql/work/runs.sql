-- The runs of Automations: what waits, what a Worker has now, and how each ended.
--
--   waiting ──> a Worker has it, for a time ──> over: done, nothing to do, refused, failed
--      ^                    │
--      └────────────────────┘  given back, put off, or its time ran out
--
-- A run is no Node: it is in no search, and a million of them slow nothing. Its number follows from its Automation and from what caused it, so one cause starts one
-- run, whichever process queues it. What stands in the row:
--   body      {"input": what it begins with}
--   reached   {"step", "kept"}: the last Step that was done, for whoever goes on
--   result    {"state", "why"?, "step"?, "wrote"?, "aside"?}
SET ROLE core_owner;

-- ---- What others call: the Worker

-- * Queues one. False: this cause was queued before. With `result` it does not run, and this is how it ended.
-- One Group must not fill the line for all: `share` in the input is the Node on whose account it waits, and no more than runs_waiting_group_most wait on one. Without it, as from a
-- clock, only all together are counted. Whoever is refused here asks again later: nothing was kept.
CREATE FUNCTION core_queue_run(automation uuid, input jsonb, order_key text, result jsonb DEFAULT NULL) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE x uuid; most bigint := public.core_number('runs_waiting_most'); is_new boolean; clock boolean := coalesce(jsonb_typeof(input->'slot') = 'number', false);
        waiting bigint; of_one bigint;
BEGIN
  x := public.core_id_of_key(public.core_must_be('worker'), 'work:' || automation || '/' || nullif(input->>'cause', ''));
  IF result IS NULL THEN
    waiting := (SELECT count(*) FROM (SELECT 1 FROM public.run r WHERE r.ended IS NULL LIMIT most) w);
    IF waiting >= most THEN RAISE EXCEPTION 'too many runs wait already' USING ERRCODE = 'VX001', DETAIL = '{"what": "runs_waiting_most", "until": null}'; END IF;
    of_one := CASE WHEN input ? 'share' THEN public.core_number('runs_waiting_group_most', (input->>'share')::uuid) END;
    IF waiting >= of_one AND (SELECT count(*) FROM public.run r WHERE r.ended IS NULL AND r.body->'input'->>'share' = input->>'share') >= of_one
       AND NOT EXISTS (SELECT 1 FROM public.run r WHERE r.id = x) THEN
      RAISE EXCEPTION 'too many runs of one Group wait already' USING ERRCODE = 'VX001', DETAIL = '{"what": "runs_waiting_group_most", "until": null}'; END IF;
  END IF;
  -- of a longer order key the first 80 letters count: two that are alike so far go one after the other, which is only slower
  INSERT INTO public.run (id, automation, body, sched, "order", ended, result)
    VALUES (x, automation, jsonb_build_object('input', input), clock, nullif(left(order_key, 80), ''), CASE WHEN result IS NOT NULL THEN clock_timestamp() END, result)
    ON CONFLICT DO NOTHING;
  is_new := FOUND;
  IF clock THEN PERFORM public.core_slot_queued(automation, (input->>'slot')::bigint); END IF;
  IF is_new AND result->>'state' = 'nothing to do' THEN                  -- a clock that looks every minute adds no row a minute
    DELETE FROM public.run r WHERE r.automation = core_queue_run.automation AND r.id <> x AND r.began IS NULL AND r.result->>'state' = 'nothing to do'; END IF;
  RETURN is_new;
END$$;

-- * The next one, for so many seconds: an event's before the clock's, each in the order they were queued. Never one while an earlier one with its order key is open, or while a
-- Worker has any other of that key: an event's run comes before a clock's that began already. One claims at a time, so that two see each other.
-- A clock's that waited for clock_waits_most_seconds goes before the events, or it would never go while they keep coming. But while runs of the
-- clock have half of the threads the events go on, so that a clock with many Nodes does not hold them up in its turn.
-- And whoever has half of the threads already waits while somebody else's can go: else one run would wait for the two thousand that a Group has before it. Nobody else there: they
-- get them all. With one thread it goes by the order alone.
-- began: when a Worker first had it. By that time it goes until its end, however often it is tried: a service that is asked once more is asked for the same.
-- One that lost its Worker too often ends here as failed: else it would run, and ask outside services, for ever.
CREATE FUNCTION core_claim_run(seconds int)
RETURNS TABLE (run uuid, automation uuid, lease uuid, until timestamptz, input jsonb, queued timestamptz, tries int, step int, kept jsonb, began timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE most bigint := public.core_number('run_tries'); late timestamptz := clock_timestamp() - make_interval(secs => public.core_number('clock_waits_most_seconds')); r public.run; full_of text[];
BEGIN
  PERFORM public.core_must_be('worker');
  PERFORM pg_advisory_xact_lock(hashtext('core_claim_run'));
  full_of := ARRAY(SELECT x.body->'input'->>'share' FROM public.run x WHERE x.ended IS NULL AND x.lease IS NOT NULL AND x.until > clock_timestamp() AND x.body->'input' ? 'share'
                    GROUP BY 1 HAVING 2 * count(*) >= public.core_number('run_threads'));
  LOOP
    r := public.core_late_clock(late);
    IF r.id IS NULL THEN r := public.core_next_run(full_of); END IF;
    IF r.id IS NULL AND full_of <> '{}' THEN r := public.core_next_run('{}'); END IF;
    IF r.id IS NULL THEN RETURN; END IF;
    EXIT WHEN r.tries < most;
    PERFORM public.core_run_over(r.id, '{"state": "failed", "why": "too_many_tries"}');
  END LOOP;
  UPDATE public.run x SET lease = public.core_new_id(), until = clock_timestamp() + make_interval(secs => seconds), tries = x.tries + 1,
                          began = coalesce(x.began, clock_timestamp())
   WHERE x.id = r.id RETURNING * INTO r;
  RETURN QUERY SELECT r.id, r.automation, r.lease, r.until, r.body->'input', r.at, r.tries, (r.reached->>'step')::int, r.reached->'kept', r.began;
END$$;

-- The first that can go, but for those that wait on account of one of these.
CREATE FUNCTION core_next_run(but_for text[]) RETURNS public.run LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.run;
BEGIN
  SELECT * INTO r FROM public.run x
   WHERE x.ended IS NULL AND (x.until IS NULL OR x.until <= clock_timestamp()) AND (but_for = '{}' OR (x.body->'input'->>'share' = ANY (but_for)) IS NOT TRUE)
     AND NOT EXISTS (SELECT 1 FROM public.run e WHERE e.ended IS NULL AND e."order" = x."order" AND e.id <> x.id
                       AND ((e.sched, e.seq) < (x.sched, x.seq) OR (e.lease IS NOT NULL AND e.until > clock_timestamp())))
   ORDER BY x.sched, x.seq LIMIT 1 FOR UPDATE SKIP LOCKED;
  RETURN r;
END$$;

-- The first run of a clock that has waited since before this moment, unless runs of clocks have half of the threads already. With its order key it waits only for those that were queued before it.
CREATE FUNCTION core_late_clock(late timestamptz) RETURNS public.run LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.run;
BEGIN
  IF 2 * (SELECT count(*) FROM public.run x WHERE x.ended IS NULL AND x.sched AND x.lease IS NOT NULL AND x.until > clock_timestamp()) >= public.core_number('run_threads') THEN RETURN NULL; END IF;
  SELECT * INTO r FROM public.run x
   WHERE x.ended IS NULL AND x.sched AND x.at <= late AND (x.until IS NULL OR x.until <= clock_timestamp())
     AND NOT EXISTS (SELECT 1 FROM public.run e WHERE e.ended IS NULL AND e."order" = x."order" AND e.id <> x.id AND (e.seq < x.seq OR (e.lease IS NOT NULL AND e.until > clock_timestamp())))
   ORDER BY x.seq LIMIT 1 FOR UPDATE SKIP LOCKED;
  RETURN r;
END$$;

-- * Is it still held by this lease. Inside a write it holds the run until the write is over. It asks nobody who they are: a Step writes for another Account, and
-- the lease, which nobody can guess, is what proves it.
CREATE FUNCTION core_still_mine(run uuid, lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM 1 FROM public.run r WHERE r.id = core_still_mine.run AND r.lease = core_still_mine.lease AND r.ended IS NULL AND r.until > clock_timestamp() FOR UPDATE;
  RETURN FOUND;
END$$;

-- * The Worker is still at these, and has them for so many seconds from now. How many it had. One whose time was over is not had again, though nobody took it yet: another
-- run about the same Node may go by now. One that is being written in is passed over: that write holds it.
CREATE FUNCTION core_hold_runs(runs uuid[], leases uuid[], seconds int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE had int;
BEGIN
  PERFORM public.core_must_be('worker');
  UPDATE public.run r SET until = clock_timestamp() + make_interval(secs => seconds)
   WHERE r.id IN (SELECT x.id FROM public.run x WHERE x.id = ANY (runs) AND x.lease = ANY (leases) AND x.ended IS NULL AND x.until > clock_timestamp() FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS had = ROW_COUNT;
  RETURN had;
END$$;

-- * A Step is done, and this is what the next ones need. False: that is too much to keep, so that Step would be done again.
CREATE FUNCTION core_reached(run uuid, lease uuid, step int, kept jsonb) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_need_lease(run, lease);
  IF octet_length(kept::text) > public.core_number('run_kept_bytes') THEN RETURN false; END IF;
  UPDATE public.run r SET reached = jsonb_build_object('step', step, 'kept', kept) WHERE r.id = core_reached.run;
  RETURN true;
END$$;

-- * It is over.
CREATE FUNCTION core_finish_run(run uuid, lease uuid, result jsonb) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_need_lease(run, lease);
  PERFORM public.core_run_over(run, result);
END$$;

-- * It waits until then, and goes on after its last Step.
CREATE FUNCTION core_try_later(run uuid, lease uuid, until timestamptz) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_need_lease(run, lease);
  UPDATE public.run r SET lease = NULL, until = core_try_later.until WHERE r.id = core_try_later.run;
END$$;

-- * Given back before it began, and this was no try. False: it was no longer theirs. When nobody had tried it before, it did not begin either: it waits
-- as long as all Automations are switched off, and goes by the time at which it then begins.
CREATE FUNCTION core_give_back(run uuid, lease uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  UPDATE public.run r SET lease = NULL, until = NULL, tries = r.tries - 1,
                          began = CASE WHEN r.tries > 1 OR r.reached IS NOT NULL THEN r.began END
   WHERE r.id = core_give_back.run AND r.lease = core_give_back.lease AND r.ended IS NULL AND r.until > clock_timestamp();
  RETURN FOUND;
END$$;

-- ---- What others call: a Keeper who looks for what went wrong

-- * The last runs of an Automation, the newest first, with no text of anybody.
CREATE FUNCTION core_last_runs(automation uuid, most int)
RETURNS TABLE (run uuid, state text, why text, step int, queued timestamptz, began timestamptz, ended timestamptz, wrote int)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_comes_by('worker') <> 'yes' THEN PERFORM public.core_must_keep(automation, looks => true); END IF;
  RETURN QUERY
    SELECT r.id, CASE WHEN r.result ? 'aside' THEN 'aside' WHEN r.ended IS NOT NULL THEN r.result->>'state' WHEN r.lease IS NOT NULL AND r.until > now() THEN 'going' ELSE 'waiting' END,
           r.result->>'why', coalesce(r.result->>'step', r.reached->>'step')::int, r.at, r.began, r.ended, coalesce((r.result->>'wrote')::int, 0)
      FROM public.run r WHERE r.automation = core_last_runs.automation ORDER BY r.seq DESC LIMIT most;
END$$;

-- * The Automations that do nothing until their Keeper says so, in the Groups the caller keeps, the latest first. state: how its newest run ended, `failed` or `refused`, if it was not put
-- aside; or `off`: this Group switched it off, one that comes from around it too. Of each only what the caller sees.
-- Decides nothing: it lists how runs ended, where core_may_look and core_may_see say yes.
CREATE FUNCTION core_what_stopped() RETURNS TABLE (automation uuid, name text, package text, "group" uuid, state text, run uuid, ended timestamptz) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT n.id, public.core_json(n.body)->>'name', (SELECT public.core_json(i.body)->>'name' FROM public.node i WHERE i.id = public.core_package_holding(n.id)), s."group", s.state, s.run, s.ended
    FROM (SELECT l.automation, coalesce(public.core_stands_in(a.id), public.core_all_group()) AS "group", l.result->>'state' AS state, l.id AS run, l.ended
            FROM public.node a CROSS JOIN LATERAL (SELECT * FROM public.run r WHERE r.automation = a.id ORDER BY r.seq DESC LIMIT 1) l
           WHERE a.kind = 'Automation' AND l.result->>'state' IN ('failed', 'refused') AND NOT l.result ? 'aside'
          UNION ALL
          SELECT public.core_id_of_text(f.body->>'automation'), g.id, 'off', NULL, max(f.at) FROM public.node g JOIN public.fact f ON f.node = g.id AND f.body->>'kind' = 'automation switched' AND f.source = 'switch'
           WHERE g.kind = 'Group' AND g.ended IS NULL GROUP BY g.id, f.body->>'automation' HAVING NOT public.core_automation_on(public.core_id_of_text(f.body->>'automation'), g.id)) s
    JOIN public.node n ON n.id = s.automation AND n.ended IS NULL
   WHERE public.core_may_look(s."group", why => false) = 'yes' AND public.core_may_see(n.id) ORDER BY s.ended DESC, n.id $$;

-- * One that failed, or was refused for want of something that is there now, waits again and goes on after its last Step; or it is put aside: then it, and the
-- event that started it, go when their days are over.
CREATE FUNCTION core_run_again(run uuid, aside boolean DEFAULT false) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE r public.run;
BEGIN
  SELECT * INTO r FROM public.run x WHERE x.id = core_run_again.run FOR UPDATE;
  PERFORM public.core_must_keep(r.automation);                           -- no such run: no Automation, and the same refusal
  IF r.ended IS NULL OR r.result->>'state' NOT IN ('failed', 'refused') OR r.result ? 'aside' THEN
    RAISE EXCEPTION 'it did not fail, or this was done already' USING ERRCODE = '23514'; END IF;
  IF aside THEN
    UPDATE public.run x SET result = x.result || jsonb_build_object('aside', jsonb_build_object('by', public.core_caller(), 'at', now())) WHERE x.id = r.id;
    RETURN 'aside';
  END IF;
  UPDATE public.run x SET ended = NULL, result = NULL, lease = NULL, until = NULL, tries = 0 WHERE x.id = r.id;
  RETURN 'waiting';
END$$;

-- ---- What the erase asks

-- * These Nodes go for good, with the person whose they are. The runs of others' Automations name Nodes in their text, where no key leads.
--   queued for something that goes, or for the person    it goes
--   what it kept for its next Steps names one            it ends as failed, `erased`, and is put aside: without that it cannot go on, and to begin anew would do its Steps twice
-- And whatever a Worker has at this moment it loses, for it may remember one and write it down at its next Step. That was no try; the run goes on after its last Step.
-- since: only the runs that came after this moment, and nothing is taken from a Worker: for a piece, when all before were gone through once.
CREATE FUNCTION core_erase_runs(us uuid[], since timestamptz DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE ids constant jsonb := (SELECT jsonb_object_agg(x, true) FROM unnest(us) x);
BEGIN
  DELETE FROM public.run r WHERE (since IS NULL OR r.at >= since) AND public.core_names_one(r.body, ids);
  IF since IS NOT NULL THEN RETURN; END IF;
  UPDATE public.run r SET lease = NULL, until = NULL, tries = r.tries - 1 WHERE r.ended IS NULL AND r.lease IS NOT NULL AND r.until > clock_timestamp();
  UPDATE public.run r
     SET ended = coalesce(r.ended, clock_timestamp()), lease = NULL, until = NULL, reached = NULL,
         result = coalesce(r.result, jsonb_build_object('state', 'failed', 'why', 'erased', 'step', r.reached->'step'))
                  || jsonb_build_object('aside', jsonb_build_object('by', public.core_all_group(), 'at', now()))
   WHERE public.core_names_one(r.reached, ids);
END$$;

-- * The Nodes that any run names: of these the erase asks which go, and not of all that a person has.
CREATE FUNCTION core_named_in_runs() RETURNS uuid[] LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT n.id FROM public.node n WHERE n.id IN (
    SELECT m[1]::uuid FROM public.run r CROSS JOIN LATERAL regexp_matches(concat_ws(' ', r.body::text, r.reached::text), '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', 'g') m)) $$;

-- Has this text one of these ids in it. They are the keys of `ids`.
CREATE FUNCTION core_names_one(said jsonb, ids jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM regexp_matches($1::text, '[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', 'g') m WHERE $2 ? m[1]) $$;

-- ---- What the files of this folder ask

-- Holds the row until the write is over. Refused unless the run is open and this is the lease it is held by now: a late word of one who lost it changes nothing.
CREATE FUNCTION core_need_lease(run uuid, lease uuid) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  IF NOT public.core_still_mine(run, lease) THEN RAISE EXCEPTION 'this run is over, or another Worker has it' USING ERRCODE = '23514'; END IF;
END$$;

-- How far it got is kept only for one that can be begun again.
CREATE FUNCTION core_run_over(run uuid, result jsonb) RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  UPDATE public.run r SET ended = clock_timestamp(), lease = NULL, until = NULL, result = core_run_over.result,
                          reached = CASE WHEN core_run_over.result->>'state' IN ('failed', 'refused') THEN r.reached END
   WHERE r.id = core_run_over.run $$;

-- An outside event stays whole for a run it started: one that waits, goes on, or failed and was not put aside, until its days are over (failed_runs_keep_days), `ago` or longer.
CREATE FUNCTION core_run_keeps_event(r public.run, ago interval DEFAULT '0') RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(r.body->'input' ? 'event', false) AND (r.ended IS NULL OR coalesce(r.result->>'state' = 'failed' AND NOT r.result ? 'aside', false)
                                                            AND r.ended >= public.core_kept_since('failed_runs_keep_days') - ago) $$;

-- Was this run over so long ago that its days are gone, and does nothing need it: what the upkeep ends, and what the report says is late. The newest of an Automation stays. No SET:
-- so PostgreSQL puts it into the question that asks, and finds the runs by their index.
CREATE FUNCTION core_run_outlived(r public.run, ago interval DEFAULT '0') RETURNS boolean LANGUAGE sql STABLE AS $$
  SELECT ($1).ended < public.core_kept_since('runs_keep_days') - $2 AND (($1).sched OR ($1).at < public.core_read_since() - $2)
     AND NOT public.core_run_keeps_event($1, $2) AND public.core_run_has_newer($1) $$;

CREATE FUNCTION core_run_has_newer(r public.run) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.run l WHERE l.automation = ($1).automation AND l.seq > ($1).seq) $$;

-- ---- What is over. For health/upkeep.sql alone, which asks who is calling

-- One that failed and keeps its event has more days than others (failed_runs_keep_days), for somebody may still run it again. Never these: the newest of its Automation,
-- which goes with it; and one that a change started which may be read again, for it would run a second time.
CREATE FUNCTION core_end_runs(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  DELETE FROM public.run r WHERE r.id IN (
    SELECT o.id FROM public.run o
     WHERE public.core_run_outlived(o)
     ORDER BY o.ended LIMIT most FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;
