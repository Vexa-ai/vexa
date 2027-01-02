-- What time brings: whatever has had its days goes, and what waits for its moment is done; and which of it is late. The database has no clock of its own, so the Worker goes through the
-- parts every minute (api/runs/upkeep.py), through each again at once while there is more. Each is a call and a write of its own: one that fails, or takes too long, undoes no other.
SET ROLE core_owner;

-- * The parts, in the order in which they are done. `changes` comes last: it holds the whole table of Facts until the end of its write.
CREATE FUNCTION core_upkeep_parts() RETURNS SETOF text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT unnest('{rights, unseen, late, owned, given, turned, carried, texts, answers, runs, sessions, jobs, counts, events, passes, changes}'::text[]) $$;

-- * Does one of them, for at most so many; how many it did: as many as `most`, then there is more. NULL: another process is at it.
CREATE FUNCTION core_upkeep(part text, most int) RETURNS int LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM public.core_must_be('worker');
  IF NOT pg_try_advisory_xact_lock(hashtext('core_upkeep')) THEN RETURN NULL; END IF;
  CASE part
    WHEN 'rights'   THEN RETURN public.core_time_is_up(most);                           -- Rights whose time is over
    WHEN 'unseen'   THEN RETURN public.core_end_unseen(most);                           -- what an erased person left, and lies with nobody else any more
    WHEN 'late'     THEN RETURN public.core_end_late(most);                             -- what was asked of somebody, and not answered in time
    WHEN 'owned'    THEN RETURN public.core_follow_ends(most);                          -- what lost its last owner, or got one back
    WHEN 'given'    THEN RETURN public.core_give_everyone(most);                        -- what a Package has for everybody who is here
    WHEN 'turned'   THEN RETURN public.core_turn_next(most);                            -- Nodes still in the form of an earlier version
    WHEN 'carried'  THEN RETURN public.core_carry_out(most);                            -- what an install decided about what was left behind
    WHEN 'texts'    THEN RETURN public.core_let_go(most);                               -- texts and Nodes past the days their Kind keeps them
    WHEN 'answers'  THEN RETURN public.core_end_answers(most);
    WHEN 'runs'     THEN RETURN public.core_end_runs(most);
    WHEN 'sessions' THEN RETURN public.core_end_sessions(most);
    WHEN 'jobs'     THEN RETURN public.core_end_jobs(most);
    WHEN 'counts'   THEN RETURN public.core_end_counts(most);
    WHEN 'events'   THEN RETURN public.core_end_events(most);
    WHEN 'passes'   THEN RETURN public.core_end_passes(most);
    WHEN 'changes'  THEN RETURN public.core_end_changes(most);
  END CASE;
END$$;

-- Is a part a day behind: something is there a day longer than it may be. For hours so: the upkeep does not run, or cannot keep up. Of the parts that are not here nothing would show it.
-- What keeps a run, an event or a job longer is asked of the functions the upkeep asks. Every look stops at the first such row.
CREATE FUNCTION core_upkeep_late() RETURNS TABLE (part text, late boolean, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH term AS MATERIALIZED (SELECT public.core_kept_since('answers_keep_days')  - interval '1 day' AS answers,
                                    public.core_kept_since('usage_keep_days')    - interval '1 day' AS usage,
                                    public.core_kept_since('sessions_keep_days') - interval '1 day' AS sessions,
                                    public.core_kept_since('change_keep_days')   - interval '1 day' AS changes,
                                    (now() AT TIME ZONE 'UTC')::date - 1 AS day),
       ends AS MATERIALIZED (SELECT coalesce((SELECT (c.value->>'pos')::bigint FROM public.cursor c WHERE c.reader = public.core_worker_account() AND c.what = 'changes' AND c.source = c.reader), 0) AS pos)
            SELECT 'rights', EXISTS (SELECT 1 FROM public.core_rights_that_end(1) r WHERE r.until < now() - interval '1 day'), 'Rights that ran out, and no Fact says so'
  UNION ALL SELECT 'owned', EXISTS (SELECT 1 FROM public.change c WHERE c.number > e.pos AND c.day < t.day),
                   format('changes of which nobody looked what ends with its owner: %s', greatest(public.core_newest_number() - e.pos, 0)) FROM term t, ends e
  UNION ALL SELECT 'texts', EXISTS (SELECT 1 FROM public.cursor c WHERE c.reader = public.core_worker_account() AND c.what = 'upkeep' AND (c.value->>'day')::date < t.day),
                   'the round of the day through what goes after a term' FROM term t
  UNION ALL SELECT 'answers', EXISTS (SELECT 1 FROM public.done d WHERE d.at < t.answers), 'answers to writes' FROM term t
  UNION ALL SELECT 'runs', EXISTS (SELECT 1 FROM public.run r WHERE public.core_run_outlived(r, ago => '1 day')),
                   'runs that ended; the newest of each Automation stays, and one that failed has a term of its own'
  UNION ALL SELECT 'sessions', EXISTS (SELECT 1 FROM public.session s WHERE s.used < t.sessions), 'sessions, by when they were last used' FROM term t
  UNION ALL SELECT 'jobs', EXISTS (SELECT 1 FROM public.cursor c WHERE c.what = 'job' AND c.at < t.sessions AND NOT public.core_job_needed(c)), 'jobs that nobody needs any more' FROM term t
  UNION ALL SELECT 'counts', EXISTS (SELECT 1 FROM public.usage u WHERE u.day < (t.usage AT TIME ZONE 'UTC')::date), 'counts of a day' FROM term t
  UNION ALL SELECT 'events', EXISTS (SELECT 1 FROM public.fact f WHERE public.core_event_outlived(f, ago => '1 day')), 'events from outside that no reader and no run needs'
  UNION ALL SELECT 'passes', EXISTS (SELECT 1 FROM public.pass p WHERE p.until < now() - interval '1 day'), 'codes and logins that ran out'
  -- the day of the highest number stays however old it is: from it the next number is known (reading/changes.sql)
  UNION ALL SELECT 'changes', EXISTS (SELECT 1 FROM public.change c WHERE c.day < (t.changes AT TIME ZONE 'UTC')::date
                                         AND (c.number IS NULL OR c.day < (SELECT h.day FROM public.change h WHERE h.number IS NOT NULL ORDER BY h.number DESC LIMIT 1))),
                   'days of news; a reader who is behind may hold one' FROM term t $$;
