-- Whose job it is. A key acts in somebody's name, so a job is given only if that person wanted it, and no word in a text says that. The database marks each write of a text
-- or a link by whose hand it was made; nobody else can write such a mark:
--   "hand": "press"                    the person themselves, in the browser
--   "hand": "grant", "grant", "for"    an Automation, by the Grant of this person
--   "hand": "job"                      whoever does this very job
-- From the marks it keeps the yes of the person beside the job, in its row of `cursor`: "asked": {"fact": the write that asked, "for": whom, "grant"?, "at", "stage": where
-- it waits, "what": the Node in which stands what was asked for, "rev": as it was then, "waits": does it stand there now}. It is given by the write that brings the Node
-- to the stage where it waits, or has it name another such Node there. An Automation makes a job in several writes and names that Node last: until then nobody has asked,
-- and nobody takes it. The yes ends for good, and the job waits for nobody until it is asked for anew, when after that
--   anybody else changed the text, or a link that goes out from it: it is no longer what they asked for. What the Automation that asked by their Grant writes
--   afterwards without it is no other's
--   anybody at all, whoever does the job too, had it name another Node of what was asked for
--   whoever does the job tied it to something, or untied it: what it is about and what it follows they asked for too. An agent writes in the text, and ties what it made to the job
--   anybody else brought the job back after it had ended, or that Node. Ended, neither is done; brought back by the person whose yes it was, it goes on
-- When the Account of whose yes it was ends, or is being erased, nobody could take the job any more: it ends too, in the same write, unless it is over already, and its row goes.
-- That Node itself nobody changes (`stays`, packages/kinds.sql): what the job may cost, which words go out and to whom, which model and by whose consent. So whoever does the job
-- reads it, and writes in the job alone. The yes is for one version of it, "rev": where a Package gave it a new form since, it is asked for anew. And it does not matter how long the
-- Facts of the edits are kept.
-- What the person says of it in the middle, that it may go on or that it may not, stands in a third Node, in the Group they have for themselves: the core reads it, and no agent.
-- And whoever has the job loses it at once when a press takes it from the stage where it waits, or brings it there: the person gives it to their own agent, or takes it
-- back, in the middle of it. The next one goes on from the place it got to.
SET ROLE core_owner;

-- ---- The marks

-- By whose hand. An agent in a chat has a session, also in the browser: what it writes is no press. Of a link only the Node it goes out from is told, as with `through`:
-- whoever sees the other one alone does not learn for whom an Automation tied it.
CREATE FUNCTION core_say_hand() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a constant public.core_acting := public.core_said();
BEGIN
  IF a.automation IS NOT NULL THEN
    IF a.by_grant IS NOT NULL THEN NEW.body := NEW.body || jsonb_build_object('hand', 'grant', 'grant', a.by_grant, 'for', a.acts_for); END IF;
  ELSIF a.session IS NOT NULL THEN
    IF EXISTS (SELECT 1 FROM public.session s WHERE s.id = a.session AND s.job = NEW.node AND public.core_has_job(s)) THEN
      NEW.body := NEW.body || '{"hand": "job"}'; END IF;
  ELSIF public.core_in_person() AND NEW."by" = a.account THEN                -- what comes back along with something the Brain signs, and it is no press
    NEW.body := NEW.body || '{"hand": "press"}';
  END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER e_hand BEFORE INSERT ON fact FOR EACH ROW
  WHEN (NEW.source = 'core' AND (NEW.body->>'op' IN ('node.create', 'node.edit', 'node.unend') OR (NEW.body->>'op' LIKE 'link.%' AND NEW.body->>'side' = 'src'))) EXECUTE FUNCTION core_say_hand();

-- What an agent in a chat writes at a job says its session as its cause, as nodes/facts.sql writes it for the key of a job. After that one, which refuses a cause that
-- the caller wrote.
CREATE FUNCTION core_say_job() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE a constant public.core_acting := public.core_said(); s public.session;
BEGIN
  IF a.session IS NULL OR NEW.body ? 'cause' THEN RETURN NEW; END IF;
  SELECT * INTO s FROM public.session x WHERE x.id = a.session;
  IF public.core_has_job(s) THEN NEW.body := NEW.body || jsonb_build_object('cause', jsonb_build_object('session', s.id)); END IF;
  RETURN NEW;
END$$;
CREATE TRIGGER e_job_cause BEFORE INSERT ON fact FOR EACH ROW EXECUTE FUNCTION core_say_job();

-- ---- The yes

-- Is the yes that this key was given for still there. Asked when the job is taken, and at every call of its key.
CREATE FUNCTION core_yes_stands(job uuid, person uuid, terms jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.cursor c WHERE c.reader = $1 AND c.what = 'job' AND public.core_is_as_asked(c.value->'asked') AND public.core_asked_for_it(c.value->'asked', $2, $3)) $$;

-- * Is what was asked for still there, word for word as it was then. asked: as it stands with the job.
CREATE FUNCTION core_is_as_asked(asked jsonb) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.node q WHERE q.id = ($1->>'what')::uuid AND q.rev = ($1->>'rev')::int AND q.ended IS NULL) $$;

-- Gives, keeps or ends the yes, after each write that touched a job, and takes the job from whoever has it when a press moved it. One that comes back from a last stage
-- begins from the beginning. One that nobody who works by itself could take is refused here, where it is asked for. One that was not over goes on from its place, and
-- what it has cost still counts: only its longest time begins anew.
CREATE FUNCTION core_keep_yes() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE f record; was jsonb; asked jsonb; is_new jsonb; named uuid; again boolean; moved boolean; signed uuid; by_itself boolean;
BEGIN
  FOR f IN WITH gone AS (DELETE FROM public.cursor c USING added a WHERE c.what = 'job' AND c.value->'asked'->>'for' = a.node::text
                            AND a.source = 'core' AND a.body->>'op' = 'node.end' RETURNING c.reader, c.value->'ends' AS ends, a.id)
           SELECT n.id AS job, g.id AS because FROM gone g JOIN public.node n ON n.id = g.reader WHERE n.ended IS NULL AND NOT public.core_at_stage(n.body, g.ends) ORDER BY n.id LOOP
    signed := public.core_write_as(public.core_worker_account()); by_itself := public.core_begin_by_itself();      -- whoever ends the Account may not see the job
    PERFORM public.core_end_do(f.job, 'asker', f.because);
    PERFORM public.core_end_by_itself(by_itself), public.core_write_as(signed);
  END LOOP;
  -- What was asked for came back: by the hand of whose yes it is, or with the job itself, and then that one is looked at below. By any other hand the yes is over
  FOR f IN SELECT a.node, a.by, a.body AS mark FROM added a WHERE a.source = 'core' AND a.body->>'op' = 'node.unend' LOOP
    UPDATE public.cursor c SET value = c.value - 'asked', since = now(), at = now()
     WHERE c.what = 'job' AND c.value->'asked'->>'what' = f.node::text AND (f.mark->>'hand' = 'press' AND c.value->'asked'->>'for' = f."by"::text) IS NOT TRUE
       AND NOT (f.mark->>'reason' = 'owner' AND EXISTS (SELECT 1 FROM public.fact e JOIN public.fact o ON o.node = c.reader AND o.id = (e.body->>'because')::bigint
                                                         WHERE e.node = f.node AND e.id = (f.mark->>'undoes')::bigint));
  END LOOP;
  FOR f IN
    SELECT a.id, a.node, a.by, a.at, a.body AS mark, a.before, n.kind, n.body AS now, a.body->>'op' = 'node.create' AS made, a.body->>'op' NOT IN ('node.create', 'node.edit') AS beside
      FROM added a JOIN public.node n ON n.id = a.node
     WHERE a.source = 'core' AND (a.body->>'op' IN ('node.create', 'node.edit', 'node.unend')
                                  OR (a.body->>'op' LIKE 'link.%' AND a.body->>'side' = 'src' AND (a.body->>'kind')::int >= 100))     -- from 100 up: the links of Packages
       AND (a.body->>'hand' IN ('press', 'grant') OR EXISTS (SELECT 1 FROM public.cursor c WHERE c.reader = a.node AND c.what = 'job'))
     ORDER BY a.id
  LOOP
    SELECT c.value INTO was FROM public.cursor c WHERE c.reader = f.node AND c.what = 'job' FOR UPDATE;
    is_new := CASE WHEN NOT f.beside THEN public.core_asking(f.kind, f.made, f.before, f.now, f.id, f."by", f.at, f.mark) END;
    CONTINUE WHEN was IS NULL AND is_new IS NULL;
    named := CASE WHEN f.beside THEN (was->'asked'->>'what')::uuid ELSE public.core_what_asked(f.node, f.now) END;      -- what stands in its text was looked at when that was written
    IF is_new IS NOT NULL AND named IS NULL THEN            -- one answer for all of it: a Node the caller does not see is not there
      IF f.mark->>'hand' <> 'grant' OR NOT public.core_names_nothing(f.kind, f.now) THEN
        RAISE EXCEPTION 'a % that is asked for names what was asked for, in the same Group', f.kind USING ERRCODE = '23514'; END IF;
      is_new := NULL;                                       -- an Automation names it last, and by that write it asks
      CONTINUE WHEN was IS NULL; END IF;
    is_new := is_new || jsonb_build_object('what', named, 'rev', (SELECT q.rev FROM public.node q WHERE q.id = named));
    IF is_new IS NOT NULL AND EXISTS (SELECT 1 FROM public.core_keeps_out(ARRAY[f.node], NULL, public.core_stands_in(f.node))) THEN      -- it would wait for ever, and nobody would know why
      PERFORM public.core_refuse(public.core_kept_out(f.node, NULL, public.core_stands_in(f.node)), f.node); END IF;
    again := NOT f.beside AND NOT f.made AND public.core_at_stage(f.before, was->'ends') AND NOT public.core_at_stage(f.now, was->'ends');
    moved := was IS NOT NULL AND NOT f.beside AND NOT f.made AND f.mark->>'hand' = 'press' AND EXISTS (
      SELECT 1 FROM public.core_work_of(f.kind) w, jsonb_build_object('field', w.field, 'values', jsonb_build_array(w.value)) waits
       WHERE public.core_at_stage(f.before, waits) <> public.core_at_stage(f.now, waits));
    IF moved OR is_new IS NOT NULL THEN                      -- this write holds the Node, as whoever takes the job does: so nobody gets it between
      UPDATE public.session s SET job_until = NULL, asks_until = NULL WHERE s.job = f.node AND (s.job_until IS NOT NULL OR s.asks_until IS NOT NULL); END IF;
    asked := coalesce(is_new, CASE WHEN NOT again AND public.core_yes_lasts(was, f.mark, f."by", f.now, named)
                                   THEN was->'asked' || jsonb_build_object('waits', public.core_at_asked(was, f.now)) END);
    was := coalesce(was, '{}') - 'asked' - CASE WHEN again THEN ARRAY['began', 'last', 'place', 'micro_usd'] WHEN moved OR is_new IS NOT NULL THEN ARRAY['began', 'last'] ELSE '{}' END
           || CASE WHEN asked IS NULL THEN '{}' ELSE jsonb_build_object('asked', asked) END
           || CASE WHEN is_new IS NULL THEN '{}' ELSE (SELECT jsonb_build_object('ends', jsonb_build_object('field', w.field, 'values', w.ends)) FROM public.core_work_of(f.kind) w) END;
    INSERT INTO public.cursor AS c (reader, what, value) VALUES (f.node, 'job', was)
      ON CONFLICT ON CONSTRAINT cursor_reader_what_source_node_key DO UPDATE SET value = EXCLUDED.value, since = now(), at = now() WHERE c.value <> EXCLUDED.value;
  END LOOP;
  RETURN NULL;
END$$;
CREATE TRIGGER f_yes AFTER INSERT ON fact REFERENCING NEW TABLE AS added FOR EACH STATEMENT EXECUTE FUNCTION core_keep_yes();

-- What a Package says of a Kind whose Nodes are work: the field of its stage, the value at which it waits, those at which it is over, where it names what was asked for, and where
-- its person says something of it. No row: it is no work. This is the same for all jobs of one Kind, however many sorts of them are declared: an install that says otherwise is
-- refused (packages/install/3-check-package.sql).
CREATE FUNCTION core_work_of(kind text) RETURNS TABLE (field text, value text, ends jsonb, asked jsonb, said jsonb)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
BEGIN
  RETURN QUERY
    SELECT d.value#>>'{waits,field}', d.value#>>'{waits,value}', d.value#>'{waits,ends}', d.value->'asked', d.value->'said' FROM public.core_declared() d
     WHERE d.key LIKE 'work:%' AND d.value->>'kind' = $1 ORDER BY d.key LIMIT 1;
END$$;

-- The Node in which stands what was asked for, as this text of the job names it: of the Kind declared for it, whose Nodes stay as they were made, and in the same Group, so that
-- whoever does the job sees it. NULL: it names none, or none the caller sees.
CREATE FUNCTION core_what_asked(job uuid, now text) RETURNS uuid LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT q.id FROM public.node j CROSS JOIN LATERAL public.core_work_of(j.kind) w
         CROSS JOIN LATERAL (SELECT public.core_json($2)->>(w.asked->>'field') AS id) named
         JOIN public.node q ON q.id = CASE WHEN pg_input_is_valid(named.id, 'uuid') THEN named.id::uuid END
   WHERE j.id = $1 AND q.kind = w.asked->>'kind' AND q.ended IS NULL AND public.core_stands_in(q.id) = public.core_stands_in(j.id)
     AND public.core_kind_stays(q.kind, q.id) AND public.core_may_see(q.id) $$;

-- Does this text of a job not say yet what is asked for. Such a job nobody takes.
CREATE FUNCTION core_names_nothing(kind text, now text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_work_of($1) w WHERE w.asked IS NOT NULL AND coalesce(public.core_json($2)->>(w.asked->>'field'), '') = '') $$;

-- Does it stand where it stood when it was asked for.
CREATE FUNCTION core_at_asked(job jsonb, now text) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(public.core_json($2)->>($1->'ends'->>'field') = $1->'asked'->>'stage', false) $$;

-- The yes that this write gives; NULL: it asks for nothing. It must bring the Node to the stage where it waits, or have it name there what was asked for anew, by a press or a Grant.
CREATE FUNCTION core_asking(kind text, made boolean, before text, now text, fact bigint, by uuid, at timestamptz, mark jsonb) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT jsonb_strip_nulls(jsonb_build_object('fact', $5, 'for', CASE $8->>'hand' WHEN 'press' THEN $6::text ELSE $8->>'for' END, 'grant', $8->>'grant', 'at', $7,
                                              'stage', w.value, 'waits', true))
    FROM public.core_work_of($1) w
   WHERE $8->>'hand' IN ('press', 'grant') AND public.core_json($4)->>w.field = w.value AND ($2
     OR (public.core_json($3)->>w.field, public.core_json($3)->>(w.asked->>'field')) IS DISTINCT FROM (w.value, public.core_json($4)->>(w.asked->>'field'))) $$;

-- Does an earlier yes last through this write: made by the same person, by the same Grant or the Automations it was given to while it lives, or in the text of the job by whoever
-- does it for this person; and it names the same Node of what was asked for. Somebody else's agent, in a chat, may take the job too, and is somebody else there as
-- anywhere. Whoever is not at the job leaves it where it waits, or brings it to a last stage: elsewhere they have taken it back.
CREATE FUNCTION core_yes_lasts(job jsonb, mark jsonb, by uuid, now text, named uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(
    CASE $2->>'hand'
      WHEN 'press' THEN $3::text = $1->'asked'->>'for'
      WHEN 'grant' THEN $2->>'grant' = $1->'asked'->>'grant'
      WHEN 'job' THEN $2->>'op' = 'node.edit' AND public.core_person()::text = $1->'asked'->>'for'
      ELSE $2->>'hand' IS NULL AND public.core_grant_lives(($1->'asked'->>'grant')::uuid)
           AND $3::text = (SELECT public.core_json(g.body)->>'automation' FROM public.node g WHERE g.id = ($1->'asked'->>'grant')::uuid) END
    AND $1->'asked'->>'what' = $5::text
    AND ($2->>'hand' = 'job' OR public.core_at_asked($1, $4) OR public.core_at_stage($4, $1->'ends')), false) $$;

-- ---- What its person says in the middle

-- * What the caller's person said last of what was asked for with this job. NULL: nothing. It is asked each time, so they can switch it off in the middle.
CREATE FUNCTION core_job_said(job uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$ SELECT public.core_said_of($1, public.core_person()) $$;

-- What was asked for with this job: with the yes, and where there is none, as when an agent of their own is to do it, as its text names it.
CREATE FUNCTION core_asked_with(job uuid) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT c.value->'asked'->>'what' FROM public.cursor c WHERE c.reader = j.id AND c.what = 'job'), public.core_json(j.body)->>(w.asked->>'field'))
    FROM public.node j CROSS JOIN LATERAL public.core_work_of(j.kind) w WHERE j.id = $1 $$;

-- The same of this person. It is decided, so they wrote it by their own hand; and it is their own and in the Group they have for themselves, so nobody at the job is told. It names
-- what was asked for and not the job: asked for anew, it is asked of them anew. What they took back says nothing, and nor does what they had said before it.
CREATE FUNCTION core_said_of(job uuid, person uuid) RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN l.ended IS NULL THEN public.core_json(l.body) END FROM (
    SELECT s.body, s.ended FROM public.node j CROSS JOIN LATERAL public.core_work_of(j.kind) w
           JOIN public.node s ON s.owner = $2 AND s.kind = w.said->>'kind' AND public.core_json(s.body)->>(w.said->>'asked') = public.core_asked_with(j.id)
     WHERE j.id = $1 AND public.core_is_decided(s.kind) AND public.core_stands_in(s.id) = public.core_group_of_their_own($2) ORDER BY s.seq DESC LIMIT 1) l $$;

-- May this job be done, by what this person said of it.
CREATE FUNCTION core_is_allowed(job uuid, person uuid) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((
    SELECT public.core_person_allows(public.core_said_of(j.id, $2)->>(w.said->>'allowed'), public.core_json(q.body)->>(w.said->>'needed'))
      FROM public.node j CROSS JOIN LATERAL public.core_work_of(j.kind) w CROSS JOIN LATERAL public.core_asked_with(j.id) a(what)
           JOIN public.node q ON q.id = CASE WHEN pg_input_is_valid(a.what, 'uuid') THEN a.what::uuid END WHERE j.id = $1), true) $$;
