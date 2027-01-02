-- What an agent has open, and the job it took. While it has one it works in one Group, as all that works by itself (access/rules.sql).
--
-- A session belongs to who began it: for anybody else it is not there. The key of a job opens the Brain while the job has a holder, and it has one:
--   a session takes the job ──> says that it is alive, again and again ──> the job is over, put down, or silent too long: it waits again
-- What outlives the session stands with the job, in `cursor`, under the Node that is the job:
--   what = 'job'    one row: {"asked": the yes of its person (job-marks.sql), "place": how far it got, "began": when it was first taken since it was last asked for,
--                   "micro_usd": what its model has cost since it was last over, in millionths of a dollar, "ends": its last
--                   stages, "follows": [Nodes], "last": woken for the last time}. Its ids have no foreign key: they say what was agreed, also when one of those Nodes is
--                   gone; whether each still lives is asked at every use
SET ROLE core_owner;

-- ---- What others call: a session

-- * A new one. The oldest past the most one may have go, so an agent that begins again and again fills nothing.
CREATE FUNCTION core_new_session() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); made uuid;
BEGIN
  DELETE FROM public.session s WHERE s.id IN (
    SELECT o.id FROM public.session o WHERE o.account = me ORDER BY o.used DESC, o.id OFFSET public.core_number('sessions_most') - 1);
  INSERT INTO public.session (account) VALUES (me) RETURNING id INTO made;
  RETURN made;
END$$;

-- * What is open, and the job while its key lives. Asked at every call of an agent, so an end counts at once: of the job, of the Grant, of what it follows. And so each call is a
-- sign of life, whatever it asks for: an agent that reads for an hour is at work. It is written once a minute at most, and not once what it follows is over: that ends the job.
CREATE FUNCTION core_session_of(session uuid) RETURNS TABLE (open uuid, job uuid, job_rev int, until timestamptz)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE s public.session; longer timestamptz;
BEGIN
  SELECT * INTO s FROM public.session x WHERE x.id = core_session_of.session AND x.account = public.core_caller();
  IF NOT FOUND THEN RETURN; END IF;
  IF public.core_has_job(s) THEN longer := public.core_job_key(s); END IF;
  IF longer IS NULL THEN s.job := NULL; s.job_rev := NULL; s.job_until := NULL;
  ELSIF longer > s.job_until + interval '1 minute' AND NOT public.core_follows_over(s.job_terms) THEN
    -- not when somebody else holds the row: another call of this session says the same, and a press or whoever takes the job is right
    UPDATE public.session x SET job_until = longer, used = now()
     WHERE x.id = (SELECT y.id FROM public.session y WHERE y.id = s.id AND y.job_until = s.job_until FOR UPDATE SKIP LOCKED);
    IF FOUND THEN s.job_until := longer; END IF;
  END IF;
  RETURN QUERY SELECT s.open, s.job, s.job_rev, s.job_until;
END$$;

-- * Opens a Node in it, or with NULL nothing. False: no session of the caller's.
CREATE FUNCTION core_open_in(session uuid, node uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller();
BEGIN
  IF node IS NOT NULL THEN PERFORM public.core_must_see(node); END IF;
  UPDATE public.session s SET open = core_open_in.node, used = now() WHERE s.id = core_open_in.session AND s.account = me;
  RETURN FOUND;
END$$;

-- ---- What others call: its job

-- * Takes a job: with a key, for the person who asked for it; or in a chat, for the person whose chat it is. Either way nobody else has it meanwhile. The row of the Node
-- is held until the write is over, so of two who come at once the second finds it taken. A chat may also take what nobody asked for, but not what does not
-- say yet what it asks for: an Automation is still making it.
-- Whether they may write in it is asked once they have it, for from then on they work in the one Group of this job. A no undoes the taking.
-- Decides nothing: it writes who has the job, and says no where core_held_by_other, core_yes_stands (did they ask for it), core_is_allowed or core_must has answered no.
CREATE FUNCTION core_take_job(session uuid, node uuid, rev int, terms jsonb) RETURNS TABLE (until timestamptz, place text, micro_usd bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); by_its_key constant boolean := public.core_comes_by('job') = 'yes'; s public.session; n public.node; was jsonb; direct uuid[];
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.session x WHERE x.id = core_take_job.session AND x.account = me) THEN RETURN; END IF;
  PERFORM public.core_must_see(node);
  SELECT * INTO n FROM public.node x WHERE x.id = core_take_job.node FOR NO KEY UPDATE;           -- the Node before the session, as in core_my_job
  SELECT * INTO s FROM public.session x WHERE x.id = core_take_job.session AND x.account = me FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  IF s.first_job IS NOT NULL AND s.job IS NULL AND by_its_key THEN
    RAISE EXCEPTION 'the job of this session is gone: begin a new session' USING ERRCODE = '23514'; END IF;
  IF n.rev IS DISTINCT FROM rev THEN
    RAISE EXCEPTION 'the job was changed: read it again' USING ERRCODE = '40001', CONSTRAINT = 'node_rev', DETAIL = jsonb_build_object('rev', n.rev)::text; END IF;
  IF n.ended IS NOT NULL OR public.core_at_stage(n.body, terms->'ends') THEN RAISE EXCEPTION 'this job is over' USING ERRCODE = '23514', DETAIL = 'over'; END IF;
  -- the same person in a new chat goes on with it, by whichever program they let in, and the older chat hears `taken` when it next writes there. Not from the key of a job: that
  -- one was asked for, by a press
  IF NOT by_its_key AND NOT terms ? 'asked' THEN
    UPDATE public.session x SET job_until = NULL, asks_until = NULL
     WHERE x.job = n.id AND x.id <> s.id AND public.core_with_its_person(x.account) && public.core_with_its_person(me) AND NOT x.job_terms ? 'asked'; END IF;
  IF public.core_held_by_other(n.id, s.id) THEN RAISE EXCEPTION 'somebody else has this job' USING ERRCODE = '55P03', DETAIL = 'taken'; END IF;
  IF public.core_names_nothing(n.kind, n.body) THEN RAISE EXCEPTION 'this job does not say what is asked for' USING ERRCODE = '23514'; END IF;
  IF (terms ? 'asked' OR by_its_key) AND NOT public.core_yes_stands(n.id, me, terms) THEN
    RAISE EXCEPTION 'you did not ask for this job, or somebody changed it since' USING ERRCODE = '23514'; END IF;
  IF NOT public.core_is_allowed(n.id, public.core_person()) THEN RAISE EXCEPTION 'its person has not said yes to this job' USING ERRCODE = '23514'; END IF;

  SELECT c.value INTO was FROM public.cursor c WHERE c.reader = n.id AND c.what = 'job' FOR UPDATE;
  direct := public.core_followed(terms);
  was := jsonb_build_object('began', now()) || coalesce(was - 'last', '{}') || jsonb_build_object('follows', to_jsonb(direct), 'ends', terms->'ends');
  INSERT INTO public.cursor AS c (reader, what, value) VALUES (n.id, 'job', was)
    ON CONFLICT ON CONSTRAINT cursor_reader_what_source_node_key DO UPDATE SET value = EXCLUDED.value, since = now(), at = now();

  UPDATE public.session x SET job = n.id, job_rev = n.rev, job_until = NULL, job_terms = terms, asks_until = NULL, first_job = coalesce(x.first_job, now()), used = now()
   WHERE x.id = s.id RETURNING * INTO s;
  until := public.core_job_key(s);
  IF until IS NULL AND (was->>'began')::timestamptz <= now() - make_interval(hours => public.core_number('job_longest_hours')::int) THEN
    RAISE EXCEPTION 'this job goes on for longer than a job may' USING ERRCODE = '23514', DETAIL = 'over'; END IF;
  IF until IS NULL THEN RAISE EXCEPTION 'what this job follows, or the Grant it was given by, is not there for you' USING ERRCODE = '23514'; END IF;
  IF (terms->>'paid')::boolean AND NOT public.core_room_for(s) THEN
    RAISE EXCEPTION 'as many jobs are at work as may be: it goes on waiting' USING ERRCODE = 'VX001', DETAIL = '{"what": "jobs_at_once", "until": null}'; END IF;
  UPDATE public.session x SET job_until = core_take_job.until WHERE x.id = s.id;
  PERFORM public.core_must('write', node);
  place := was->>'place';
  micro_usd := coalesce((was->>'micro_usd')::bigint, 0);
  RETURN NEXT;
END$$;

-- * A sign of life, and how far it got. How long the key lasts from now on. A place is a number, an id, or the sealed place of `changes`: 200 characters are enough for any.
CREATE FUNCTION core_still_at_it(session uuid, place text DEFAULT NULL) RETURNS timestamptz
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s public.session; was jsonb; at_last boolean; until timestamptz;
BEGIN
  IF length(place) > 200 THEN RAISE EXCEPTION 'a place is at most 200 characters' USING ERRCODE = '22023'; END IF;
  s := public.core_my_job(session);
  IF s.id IS NULL THEN RETURN NULL; END IF;
  SELECT c.value INTO was FROM public.cursor c WHERE c.reader = s.job AND c.what = 'job' FOR UPDATE;
  -- What it follows has come to its last stage: once more from now on, to finish, and no further.
  at_last := public.core_follows_over(s.job_terms);
  until := CASE WHEN at_last AND was ? 'last' THEN s.job_until ELSE public.core_job_key(s) END;
  UPDATE public.session x SET job_until = until, used = now() WHERE x.id = s.id;
  UPDATE public.cursor c SET value = c.value - 'last' || CASE WHEN at_last THEN '{"last": true}' ELSE '{}' END::jsonb
                                     || jsonb_strip_nulls(jsonb_build_object('place', core_still_at_it.place)), at = now()
   WHERE c.reader = s.job AND c.what = 'job';
  RETURN until;
END$$;

-- * May a model be asked for it now, and with `answered`: the answer is there. Counted is a job from its question until a little after the answer, so that it
-- keeps its turn while its Tools work. A job of an agent with a model of its own costs the Brain nothing and is never counted.
CREATE FUNCTION core_ask_model(session uuid, answered boolean DEFAULT false) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE s public.session := public.core_my_job(session); how_long int;
BEGIN
  IF s.id IS NULL THEN RETURN false; END IF;
  IF (s.job_terms->>'paid')::boolean IS NOT TRUE THEN RETURN true; END IF;
  IF NOT answered AND NOT public.core_room_for(s) THEN RETURN false; END IF;
  how_long := public.core_number(CASE WHEN answered THEN 'turn_kept_minutes' ELSE 'model_answer_minutes' END);
  UPDATE public.session x SET asks_until = clock_timestamp() + make_interval(mins => how_long), used = now() WHERE x.id = s.id;
  RETURN true;
END$$;

-- * An answer of a model for this job cost so much. It is added up with the job, so whoever takes it next goes on from there and not from nought. The Brain writes it and
-- not whoever asked: they may have lost the job while the model was at it, and it was paid all the same.
CREATE FUNCTION core_add_cost(job uuid, micro_usd bigint) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  UPDATE public.cursor c SET value = c.value || jsonb_build_object('micro_usd', coalesce((c.value->>'micro_usd')::bigint, 0) + core_add_cost.micro_usd), at = now()
   WHERE c.reader = core_add_cost.job AND c.what = 'job';
END$$;

-- * Who has this job now: the program that took it, or else the Account it is done for. NULL: nobody, or the caller does not see the job.
CREATE FUNCTION core_job_holder(node uuid) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((s.job_terms->>'program')::uuid, s.account) FROM public.core_access(ARRAY[$1]) x JOIN public.session s ON s.job = x.id WHERE public.core_has_job(s) $$;

-- * Done with it, or given up: the key ends here. Which job it was stays known.
CREATE FUNCTION core_leave_job(session uuid) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller();
BEGIN
  UPDATE public.session s SET job_rev = NULL, job_until = NULL, asks_until = NULL, used = now() WHERE s.id = core_leave_job.session AND s.account = me;
  RETURN FOUND;
END$$;

-- * Does this text stand at that stage: a field and the values that mean it, {"field": "status", "values": ["done", "stopped"]}.
CREATE FUNCTION core_at_stage(body text, stage jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(stage->'values' ? (public.core_json(body)->>(stage->>'field')), false) $$;

-- These Nodes, and what those of them that are jobs follow themselves, to the last one.
CREATE FUNCTION core_follows_all(direct uuid[]) RETURNS uuid[] LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH RECURSIVE f(id) AS (
    SELECT unnest(direct)
    UNION
    SELECT x::uuid FROM f JOIN public.cursor c ON c.reader = f.id AND c.what = 'job', jsonb_array_elements_text(c.value->'follows') x)
  SELECT coalesce(array_agg(f.id), '{}') FROM f $$;

-- * It has a job now: neither put down nor silent for too long. By the clock and not by the beginning of the write, for the write may have waited for the Node meanwhile.
CREATE FUNCTION core_has_job(s public.session) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT s.job IS NOT NULL AND coalesce(s.job_until > clock_timestamp(), false) $$;

-- * Has another session this job; session NULL: has anybody.
CREATE FUNCTION core_held_by_other(job uuid, session uuid) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.session s WHERE s.job = $1 AND s.id IS DISTINCT FROM $2 AND public.core_has_job(s)) $$;

-- * Is there room for one more model to be asked, in all and for this person. beside: a session that is not counted.
CREATE FUNCTION core_has_room(person uuid, beside uuid DEFAULT NULL) RETURNS boolean LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) < public.core_number('jobs_at_once') AND count(*) FILTER (WHERE s.account = $1) < public.core_number('jobs_at_once_person')
    FROM public.session s WHERE s.asks_until > clock_timestamp() AND s.id IS DISTINCT FROM $2 $$;

-- * Those not used for so many days go.
CREATE FUNCTION core_end_sessions(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n int;
BEGIN
  DELETE FROM public.session s WHERE s.id IN (
    SELECT o.id FROM public.session o WHERE o.used < public.core_kept_since('sessions_keep_days') ORDER BY o.used LIMIT most FOR UPDATE SKIP LOCKED);
  GET DIAGNOSTICS n = ROW_COUNT;
  RETURN n;
END$$;

-- * Is a job still needed, however old: it waits with a yes, a session has it or had it, or another job follows it. core/sql/health asks it too.
-- It is asked once for each old job, so it never reads a table whole (enable_seqscan), whatever PostgreSQL guesses of its size: the index cursor_follows finds who follows.
CREATE FUNCTION core_job_needed(job public.cursor) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
  SELECT coalesce(($1).value->'asked'->'waits' = 'true' AND public.core_is_as_asked(($1).value->'asked'), false)
      OR EXISTS (SELECT 1 FROM public.session s WHERE s.job = ($1).reader)
      OR EXISTS (SELECT 1 FROM public.cursor o WHERE o.what = 'job' AND o.value->'follows' ? ($1).reader::text) $$;

-- * How far a job got goes too.
CREATE FUNCTION core_end_jobs(most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE gone uuid[];
BEGIN
  gone := ARRAY(SELECT c.reader FROM public.cursor c WHERE c.what = 'job' AND c.at < public.core_kept_since('sessions_keep_days') AND NOT public.core_job_needed(c)
                 ORDER BY c.at LIMIT most FOR UPDATE SKIP LOCKED);
  DELETE FROM public.cursor c WHERE c.reader = ANY (gone) AND c.what = 'job';
  RETURN cardinality(gone);
END$$;

-- ---- What only this file uses: a job and its key

-- What a job follows by its own terms: the Node it waits on, and the one whose last stage is the end of it.
CREATE FUNCTION core_followed(terms jsonb) RETURNS uuid[] LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT ARRAY(SELECT DISTINCT x::uuid FROM unnest(ARRAY[terms->>'follows', terms->'last_stage'->>'node']) x WHERE x IS NOT NULL ORDER BY 1) $$;

-- Has what this job follows come to its last stage.
CREATE FUNCTION core_follows_over(terms jsonb) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node n WHERE n.id = coalesce($1->'last_stage'->>'node', $1->>'follows')::uuid AND public.core_at_stage(n.body, $1->'last_stage')) $$;

-- Until when the key of its job may live from now on; NULL: not at all, as when the job is no longer what its person asked for, or they said no. The rule about silence and about what was
-- given stands in access.
CREATE FUNCTION core_job_key(s public.session) RETURNS timestamptz LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF s.job_terms ? 'asked' AND NOT public.core_yes_stands(s.job, s.account, s.job_terms) OR NOT public.core_is_allowed(s.job, public.core_person()) THEN RETURN NULL; END IF;
  RETURN (SELECT public.core_job_key_until(public.core_person(), (s.job_terms->>'grant')::uuid, (s.job_terms->>'program')::uuid,
                                            public.core_follows_all(public.core_followed(s.job_terms)), (c.value->>'began')::timestamptz)
            FROM public.node n JOIN public.cursor c ON c.reader = n.id AND c.what = 'job'
           WHERE n.id = s.job AND n.ended IS NULL AND NOT public.core_at_stage(n.body, s.job_terms->'ends'));
END$$;

-- The caller's session with the job it has, held until the write is over. An empty row: no session of the caller's. Refused: it has the job no longer. The Node is held
-- first, as whoever takes the job does: so a last sign of life and the next one who takes it see each other.
CREATE FUNCTION core_my_job(session uuid) RETURNS public.session LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE me constant uuid := public.core_caller(); s public.session;
BEGIN
  PERFORM 1 FROM public.node n WHERE n.id = (SELECT x.job FROM public.session x WHERE x.id = core_my_job.session AND x.account = me) FOR NO KEY UPDATE;
  SELECT * INTO s FROM public.session x WHERE x.id = core_my_job.session AND x.account = me FOR UPDATE;
  IF NOT FOUND THEN RETURN NULL; END IF;
  IF public.core_held_by_other(s.job, s.id) THEN RAISE EXCEPTION 'this job goes on in another chat, or with another agent' USING ERRCODE = '55P03', DETAIL = 'taken'; END IF;
  IF NOT public.core_has_job(s) OR public.core_job_key(s) IS NULL THEN
    RAISE EXCEPTION 'the job is over, was put down, was silent for too long, or is no longer what was asked for' USING ERRCODE = '23514', DETAIL = 'over'; END IF;
  RETURN s;
END$$;

-- Is there room for this session (core_has_room), asked one after the other, so that two do not take the last place together.
CREATE FUNCTION core_room_for(s public.session) RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtext('core_room_for'));
  RETURN public.core_has_room(s.account, s.id);
END$$;
