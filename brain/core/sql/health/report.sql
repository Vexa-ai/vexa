-- Is this Brain well: a report in numbers and names, with no word that a person wrote. For whoever runs the Brain (shared/deploy/run/verify).
-- It is asked for part by part, so that each has a limit of time of its own, and one that cannot be read holds up no other. The part that goes
-- through all Nodes does it piece by piece: in a large Brain it takes longer, and still looks at every one.
SET ROLE core_owner;

-- * The parts, what matters most first. must_be_nought: anything else is a fault.
CREATE FUNCTION core_report_parts() RETURNS TABLE (part text, must_be_nought boolean) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES ('groups_the_worker_got_into', true), ('names_that_lead_nowhere', true), ('groups_nobody_keeps', true),
         ('writes_answered_before_they_are_kept', true), ('a_write_finds_no_room', true), ('worker_is_off', true), ('automations_put_aside', true), ('broker_key_ends', true), ('groups_nobody_kept_before', false), ('late', false) $$;
GRANT EXECUTE ON FUNCTION core_report_parts() TO core_reader;

-- * A line for each number of this part.
--   looked_at    what was read to know it; with value NULL, why there is none. NULL is never nought
--   left_out     value is NULL because somebody held the table, or the time was over: ask again later. Else it is NULL because the reading itself failed
--   go_on        there is more: ask again with this as `after`, and add up the values of one name. NULL: that was all
CREATE FUNCTION core_report(part text, after uuid DEFAULT NULL) RETURNS TABLE (name text, value bigint, looked_at text, left_out boolean, go_on uuid)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET lock_timeout = '200ms' AS $$
DECLARE begins uuid := coalesce(after, '00000000-0000-0000-0000-000000000000'); ends uuid;
  by_piece boolean := part = 'groups_nobody_keeps';
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_report_parts() p WHERE p.part = core_report.part) THEN RAISE EXCEPTION 'the report has no such part' USING ERRCODE = '22023'; END IF;
  BEGIN
    IF by_piece THEN
      -- a hundred thousand Nodes: seconds, where core_reader may ask for two minutes
      ends := (SELECT n.id FROM public.node n WHERE n.id > begins ORDER BY n.id OFFSET 99999 LIMIT 1);
      RETURN QUERY EXECUTE format('SELECT p.name, p.value, p.looked_at, false, $3 FROM public.%I($1, $2) p ORDER BY p.name', 'core_report_' || part)
        USING begins, coalesce(ends, 'ffffffff-ffff-ffff-ffff-ffffffffffff'), ends;
    ELSE
      RETURN QUERY EXECUTE format('SELECT p.name, p.value, p.looked_at, false, NULL::uuid FROM public.%I() p ORDER BY p.name', 'core_report_' || part);
    END IF;
  EXCEPTION
    WHEN lock_not_available THEN RETURN QUERY SELECT part, NULL::bigint, 'left out: somebody holds the table', true, ends;
    WHEN query_canceled     THEN RETURN QUERY SELECT part, NULL::bigint, 'left out: it took longer than core_reader may ask', true, ends;
    WHEN OTHERS             THEN RETURN QUERY SELECT part, NULL::bigint, 'could not be read: ' || SQLSTATE, false, ends;
  END;
END$$;
GRANT EXECUTE ON FUNCTION core_report(text, uuid) TO core_reader;

-- Below, core_report_<part> works each out. One by piece is given two ids: it looks at the Nodes after the first, up to the second.

-- ---- What must be nought

-- The Worker has no Right in any Group: with one it would see and do in its own name what is asked of it in the name of others.
CREATE FUNCTION core_report_groups_the_worker_got_into() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'groups_the_worker_got_into', count(*), 'the Groups in which the Worker''s Account has a Right'
    FROM public.core_groups_of(public.core_worker_account()) $$;

-- A name stands in the place of an Account or a Group. When that is gone, nobody can ask for the name any more.
CREATE FUNCTION core_report_names_that_lead_nowhere() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'names_that_lead_nowhere', count(*), 'the Facts that keep a name, and whether its place is there'
    FROM public.fact f WHERE f.source = 'core' AND f.body ? 'key' AND f.body ? 'within'
     AND NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = (f.body->>'within')::uuid) $$;

-- Which of these Groups the move brought so, with nobody who keeps them: it wrote that on each.
CREATE FUNCTION core_came_without_keeper(groups uuid[]) RETURNS SETOF uuid LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT f.node FROM public.fact f WHERE f.node = ANY ($1) AND f.source = 'core' AND f.body->>'op' = 'group.nobody_kept_it' $$;

-- A living Group where somebody may change something and nobody decides who may. Not one that is open all the way out to «all»: it is kept by whoever keeps «all», and a new Brain
-- waits for its first Keeper.
CREATE FUNCTION core_report_groups_nobody_keeps(begins uuid, ends uuid) RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'groups_nobody_keeps', count(*), 'every Group that has not ended, and who has a Right there'
    FROM public.core_left_without_keeper(ARRAY(SELECT n.id FROM public.node n WHERE n.id > begins AND n.id <= ends AND n.kind = 'Group' AND n.ended IS NULL)) alone(id)
   WHERE NOT EXISTS (SELECT 1 FROM public.core_groups_around(ARRAY[alone.id]) w WHERE w.open AND w."group" = public.core_all_group())
     AND EXISTS (SELECT 1 FROM public.core_who_is_in(ARRAY[alone.id], at_least => public.core_right_of('change')))
     AND NOT EXISTS (SELECT public.core_came_without_keeper(ARRAY[alone.id])) $$;      -- groups_nobody_kept_before says those

-- A write is answered when it is on the disk. run/start says so for this database; somebody may have said otherwise since, for the server or for a user of it.
CREATE FUNCTION core_report_writes_answered_before_they_are_kept() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'writes_answered_before_they_are_kept', (current_setting('synchronous_commit') = 'off')::int::bigint, 'synchronous_commit, as it is for whoever asks this' $$;

-- A disk that is full refuses all that is new, and who only reads sees nothing of it. So it is tried, with as much as two pieces of the server's own log: one that finds no room for the next
-- piece stops. It is a sort that does not go into memory: its file is gone at once, and stands in no log.
CREATE FUNCTION core_report_a_write_finds_no_room() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET work_mem = '64kB' AS $$
DECLARE no_room boolean := false;
BEGIN
  BEGIN PERFORM count(*) FROM (SELECT n || repeat('x', 8000) AS long FROM generate_series(1, 4096) n ORDER BY long OFFSET 1) sorted;
  EXCEPTION WHEN disk_full THEN no_room := true;
  END;
  RETURN QUERY SELECT 'a_write_finds_no_room', no_room::int::bigint, 'a write of 32 MiB, tried just now. While it finds no room nothing new is taken; reading goes on';
END$$;

-- Whoever switches the Worker off for an hour, or moves a Brain here, may forget it. What it has not read is kept as long as the news of a change (reading/changes.sql).
CREATE FUNCTION core_report_worker_is_off() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'worker_is_off', w.off::int::bigint, CASE WHEN NOT w.off THEN 'the Setting worker_on' ELSE
         format('the Worker is off since %s UTC, nothing begins by itself; after %s days what waits is lost', (
           SELECT to_char(f.at AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') FROM public.fact f
            WHERE f.node = public.core_all_group() AND f.source = 'setting' AND f.body->>'key' = 'worker_on' ORDER BY f.id DESC LIMIT 1), public.core_setting('change_keep_days') #>> '{}') END
    FROM (SELECT public.core_setting('worker_on') <> 'true' AS off) w $$;

-- An Automation that cannot work, or asks for more than the Settings allow, is put aside by the Worker (api/runs/load.py), and nothing it was to do is done. It counts while its
-- newest run says so of the version in force; a Keeper who knows of it puts that run aside, and it counts no more.
CREATE FUNCTION core_report_automations_put_aside() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'automations_put_aside', count(*), concat_ws(': ', 'the newest run of each Automation in force', string_agg(a.automation || ' ' || a.why, ', ') FILTER (WHERE a.nth <= 5))
    FROM (SELECT r.automation, r.result->>'why' AS why, row_number() OVER (ORDER BY r.seq) AS nth
            FROM public.run r JOIN public.node n ON n.id = r.automation AND n.ended IS NULL
           WHERE r.result->>'state' = 'refused' AND r.result->>'why' <> 'not_in_force' AND r.body->'input'->>'cause' LIKE 'aside/' || n.rev || '/%'
             AND NOT EXISTS (SELECT 1 FROM public.run newer WHERE newer.automation = r.automation AND newer.seq > r.seq)) a $$;

-- With this key the Broker asks this Brain for everything. When it ends, every calendar and every bot stops, and only the Broker's own log says so. A new one is made by hand
-- (api/server/command.py), so it is said five days before. No key was made yet: there is no Broker, and nothing ends.
CREATE FUNCTION core_report_broker_key_ends() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'broker_key_ends', coalesce(max(k.until) < now() + interval '5 days', false)::int::bigint,
         coalesce('the last key of the Broker ends on ' || to_char(max(k.until) AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI') || ' UTC; then every calendar and bot stops', 'no key was made for a Broker')
    FROM (SELECT (f.body->>'until')::timestamptz AS until FROM public.fact f
           WHERE f.node = public.core_broker_account() AND f.source = 'signin' AND f.body->>'did' = 'key_made' AND f.body->>'kind' = 'broker'
             AND NOT EXISTS (SELECT 1 FROM public.fact b WHERE b.node = f.node AND b.source = 'signin' AND b.body->>'did' = 'key_taken_back' AND b.body->>'key' = f.body->>'key')) k $$;

-- ---- What came with the move

-- The Groups that nobody kept in the older Brain either: the move left them as they were and wrote it on each. No fault of this Brain, and whoever keeps it may settle them, one by one.
CREATE FUNCTION core_report_groups_nobody_kept_before() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'groups_nobody_kept_before', count(*), 'the Groups the move found without a Keeper, and who has a Right there now'
    FROM public.core_left_without_keeper(ARRAY(SELECT public.core_living(ARRAY(SELECT public.core_came_without_keeper(ARRAY(SELECT n.id FROM public.node n WHERE n.kind = 'Group')))))) $$;

-- ---- What is late

-- 1: this part of what is done every minute is a day behind (upkeep.sql). And two tables that are empty after every write.
CREATE FUNCTION core_report_late() RETURNS TABLE (name text, value bigint, looked_at text) LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
            SELECT 'late_' || l.part, l.late::int, l.looked_at FROM public.core_upkeep_late() l
  UNION ALL SELECT 'late_marks', EXISTS (SELECT 1 FROM public.mark)::int, 'notes of a write that is over'
  UNION ALL SELECT 'late_changes_of_no_day', EXISTS (SELECT 1 FROM public.change_default)::int, 'news of a day that no piece was made for' $$;

-- ---- What no look would find

-- * Something of the Worker itself went wrong, which no run can tell: a Fact on «all», for the Keepers of the Brain. Once a day for each `what`.
-- since: the day it began, as long as it is said again each day. names: of what it is about, never of a person.
CREATE FUNCTION core_tell_trouble(what text, count bigint DEFAULT NULL, names text[] DEFAULT NULL) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE last record; everyone constant uuid := public.core_all_group();
BEGIN
  PERFORM public.core_must_be('worker');
  PERFORM pg_advisory_xact_lock(hashtext('core_tell_trouble'));
  SELECT f.at, f.body->>'since' AS since INTO last FROM public.fact f
   WHERE f.node = everyone AND f.body->>'kind' = 'trouble' AND f.source = 'worker' AND f.body->>'what' = core_tell_trouble.what ORDER BY f.at DESC, f.id DESC LIMIT 1;
  IF last.at > now() - interval '1 day' THEN RETURN; END IF;
  INSERT INTO public.fact (node, source, body) VALUES (everyone, 'worker', jsonb_strip_nulls(jsonb_build_object('kind', 'trouble', 'what', what, 'count', count, 'names', names,
    'since', CASE WHEN last.at > now() - interval '2 days' THEN last.since ELSE to_jsonb(now()) #>> '{}' END)));
END$$;

-- * What of this was said in the last two days, for who keeps the Brain: each `what` once, as it was said last.
-- full_since: the API heard that the disk is full, which no Fact can say, for there is no room for one.
CREATE FUNCTION core_trouble(full_since timestamptz DEFAULT NULL) RETURNS SETOF jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT said.f FROM ((SELECT DISTINCT ON (f.body->>'what') f.body - 'kind' FROM public.fact f
   WHERE f.node = public.core_all_group() AND f.body->>'kind' = 'trouble' AND f.source = 'worker' AND f.at > now() - interval '2 days'
   ORDER BY f.body->>'what', f.at DESC, f.id DESC)
  UNION ALL SELECT jsonb_build_object('what', 'disk_full', 'since', full_since) WHERE full_since IS NOT NULL) said(f) WHERE public.core_may_look(public.core_all_group()) = 'yes' $$;
