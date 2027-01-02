-- Which jobs an agent may take. Whose they are, and whether that person's yes still stands, is kept beside each job as it is written: job-marks.sql.
SET ROLE core_owner;

-- * What this agent may take, what was asked for first comes first. kinds: which Nodes are work, as Packages declare it: [{kind, title, needs, beforehand}], names of fields. needs:
-- who pays: core_would_be_paid. One for which nobody would pay is not named, nor one that goes beyond the Group where it stands, in which whoever takes it works, nor one that
-- needs the word of its person first: it would be refused each time, and hold up the others. Its page says why (core_why_waits).
-- An agent of the Brain is told of everybody's, but of nobody's for whom there is no room now: it would be taken and refused, and hold up the others; a program of its person's alone.
-- one: about this Node only, and then also when somebody has it or it is over, so that core_take_job can say so. Planned anew for each call: only so does it read that one
-- alone, and not every job there is.
-- Decides nothing: it lists what was asked for, and leaves out each to which one of the rules says no.
CREATE FUNCTION core_waiting_jobs(kinds jsonb, one uuid DEFAULT NULL, most int DEFAULT 1)
RETURNS TABLE (node uuid, rev int, title text, account uuid, by_grant uuid, asked bigint, asked_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
DECLARE a constant public.core_acting := public.core_acting(); program constant boolean := public.core_comes_by('program') = 'yes';
BEGIN
  IF NOT program THEN PERFORM public.core_must_be('agent'); END IF;
  RETURN QUERY
    WITH asked AS MATERIALIZED (                                          -- who would pay comes first: it says no to the most, and costs the least
           SELECT n.id, n.rev, n.body, q.id AS what, k.title, y.fact, y."for", y."grant", y.at, y.waits, c.value->'ends' AS ends
             FROM public.cursor c
                  CROSS JOIN LATERAL jsonb_to_record(c.value->'asked') y(fact bigint, "for" uuid, "grant" uuid, at timestamptz, waits boolean, what uuid)
                  JOIN public.node n ON n.id = c.reader AND n.ended IS NULL
                  JOIN public.node q ON q.id = y.what AND public.core_is_as_asked(c.value->'asked')
                  CROSS JOIN LATERAL (SELECT public.core_json(q.body)->>x.title AS title, coalesce(x.needs, '[]') = '[]'
                                             OR public.core_would_be_paid(CASE WHEN y."grant" IS NULL THEN q.body END, y."for", x.needs, x.beforehand) AS whole
                                        FROM jsonb_to_recordset(kinds) x(kind text, title text, needs jsonb, beforehand jsonb) WHERE x.kind = n.kind ORDER BY 2 DESC LIMIT 1) k
            WHERE c.what = 'job' AND CASE WHEN one IS NULL THEN c.value->'asked'->'waits' = 'true' AND k.whole ELSE c.reader = one END),
         room AS MATERIALIZED (SELECT p."for" FROM (SELECT DISTINCT j."for" FROM asked j) p WHERE program OR one IS NOT NULL OR public.core_has_room(p."for"))
    SELECT j.id, j.rev, j.title, j."for", j."grant", j.fact, j.at FROM asked j JOIN room USING ("for")
     WHERE public.core_job_goes_on(j."for", j."grant", NULL, ARRAY[j.what], j.id)
       AND (one IS NOT NULL OR NOT EXISTS (SELECT 1 FROM public.core_keeps_out(ARRAY[j.id], NULL, public.core_stands_in(j.id))))
       AND CASE WHEN one IS NULL THEN NOT public.core_held_by_other(j.id, NULL) AND public.core_is_allowed(j.id, j."for") ELSE j.waits OR public.core_at_stage(j.body, j.ends) END
       AND (NOT program OR j."for" = a.acts_for AND public.core_may_change(j.id) AND public.core_may_see(j.what))
     ORDER BY j.at, j.fact LIMIT most;
END$$;

-- * Why this job waits and nobody takes it, in words for its page. NULL: nothing is in the way, it is over or no job, or the caller does not see it. The word of its person is that of
-- whose yes it is, and with no yes, as when an agent of their own is to do it, of whoever asked for it.
CREATE FUNCTION core_why_waits(job uuid) RETURNS text LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n public.node; asked constant jsonb := (SELECT c.value->'asked' FROM public.cursor c WHERE c.reader = core_why_waits.job AND c.what = 'job'); w record;
BEGIN
  IF NOT public.core_may_see(job) THEN RETURN NULL; END IF;
  SELECT * INTO n FROM public.node x WHERE x.id = core_why_waits.job AND x.ended IS NULL;
  SELECT * INTO w FROM public.core_work_of(n.kind);
  RETURN CASE
    WHEN w.field IS NULL OR public.core_at_stage(n.body, jsonb_build_object('field', w.field, 'values', w.ends))      THEN NULL
    WHEN NOT public.core_is_allowed(n.id, coalesce((asked->>'for')::uuid, n.owner))                                   THEN 'its person has not said yes to this job'
    WHEN NOT public.core_at_stage(n.body, jsonb_build_object('field', w.field, 'values', jsonb_build_array(w.value))) THEN NULL
    WHEN NOT public.core_is_as_asked(asked)                                                                           THEN 'nobody asks for this job as it stands now: ask for it anew'
    ELSE public.core_why_untaken(n.id) END;
END$$;

-- Would the taking find a model and a limit of money: model_for in core/api/tools/job_form.py. body: of what was asked for, if a person pressed for it. needs: a list of parts, each {field: true, or
-- the values it may have}. A part is taken from there when anything of it stands there, and else from a Node of this person's own, {kind, needs}, but never half from each. So a job
-- that names a model which is no longer offered waits, and gets no other in its place. Whether they wrote that Node by their own press, the taking asks.
-- beforehand.brain: the Brain can pay for whoever has no model, and this is what must stand on that Node: that they agreed. A job that names a model itself is never paid so.
CREATE FUNCTION core_would_be_paid(body text, person uuid, needs jsonb, beforehand jsonb) RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT NOT EXISTS (
    SELECT 1 FROM jsonb_array_elements($3) WITH ORDINALITY p(part, nth)
     WHERE NOT CASE WHEN EXISTS (SELECT 1 FROM jsonb_object_keys(p.part) f WHERE coalesce(public.core_json($1)->>f, '') <> '') THEN public.core_all_there($1, p.part)
       ELSE EXISTS (SELECT 1 FROM public.node n WHERE n.owner = $2 AND n.kind = $4->>'kind' AND n.ended IS NULL AND public.core_all_there(n.body, $4->'needs'->(p.nth::int - 1))) END)
      OR ($4 ? 'brain' AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys($3->1) f WHERE coalesce(public.core_json($1)->>f, '') <> '')
          AND EXISTS (SELECT 1 FROM public.node n WHERE n.owner = $2 AND n.kind = $4->>'kind' AND n.ended IS NULL AND public.core_all_there(n.body, $4->'brain'))) $$;

-- Has each of these fields something in it, and where values are named, one of them.
CREATE FUNCTION core_all_there(body text, part jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT NOT EXISTS (SELECT 1 FROM jsonb_each($2) f(field, among) CROSS JOIN LATERAL (SELECT coalesce(public.core_json($1)->>f.field, '') AS value) v
                      WHERE v.value = '' OR (jsonb_typeof(f.among) = 'array' AND NOT f.among ? v.value)) $$;
