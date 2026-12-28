-- Whether every row that should go by itself does go: one function, which the health report counts (operating/report.sql).
SET ROLE core_owner;

-- Whether what should go does go: each table whose rows end some days after they were done with, and whether it still holds a row more than a
-- day past its term. A term of null keeps all, so nothing is late. The look at each table stops at its first late row.
CREATE FUNCTION core_table_late() RETURNS TABLE (name text, days int, late boolean) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH d AS (SELECT public.core_keep_days('runs_keep_days') AS run, public.core_keep_days('events_keep_days') AS event, public.core_keep_days('answers_keep_days') AS answer,
                    public.core_keep_days('meters_keep_days') AS meter, public.core_keep_days('change_keep_days') AS change,
                    public.core_keep_days('sessions_keep_days') AS session)
  SELECT 'run', d.run, EXISTS (SELECT 1 FROM public.run r WHERE r.ended < now() - make_interval(days => d.run + 1)) FROM d
  UNION ALL SELECT 'fact (outside events)', d.event, EXISTS (SELECT 1 FROM public.fact f WHERE left(f.source, 7) = 'broker:' AND f.body->>'kind' = 'hook'
                                                                                           AND f.by = public.core_rule_connections() AND NOT public.core_event_held(f.id)
                                                                                           AND NOT f.body ? 'ended' AND f.at < now() - make_interval(days => d.event + 1)) FROM d
  UNION ALL SELECT 'receipt', d.answer, EXISTS (SELECT 1 FROM public.receipt r WHERE r.at < now() - make_interval(days => d.answer + 1)) FROM d
  UNION ALL SELECT 'meter', d.meter, EXISTS (SELECT 1 FROM public.meter m WHERE m.key ~ '[0-9]{4}-[0-9]{2}-[0-9]{2}$' AND right(m.key, 10) < to_char((now() AT TIME ZONE 'UTC')::date - d.meter - 1, 'YYYY-MM-DD')) FROM d
  UNION ALL SELECT 'change', d.change, EXISTS (SELECT 1 FROM public.change c WHERE c.day < (now() AT TIME ZONE 'UTC')::date - d.change - 1) FROM d
  UNION ALL SELECT 'tool_session', d.session, EXISTS (SELECT 1 FROM public.tool_session s WHERE s.used_at < now() - make_interval(days => d.session + 1)) FROM d
  UNION ALL SELECT 'consent_used', 8, EXISTS (SELECT 1 FROM public.consent_used u WHERE u.at < now() - interval '9 days')
  -- tables whose rows carry their own end: late a day after it
  UNION ALL SELECT 'session_end', 0, EXISTS (SELECT 1 FROM public.session_end x WHERE x.ends < now() - interval '1 day')
  UNION ALL SELECT 'used_once', 0, EXISTS (SELECT 1 FROM public.used_once x WHERE x.ends < now() - interval '1 day')
  UNION ALL SELECT 'signin_code', 0, EXISTS (SELECT 1 FROM public.signin_code x WHERE x.ends < now() - interval '1 day')
  UNION ALL SELECT 'own_delete', 2, EXISTS (SELECT 1 FROM public.own_delete x WHERE x.closed < now() - interval '3 days')
  -- queues taken by the machine: late when a row waits a day
  UNION ALL SELECT 'core_carry', 0, EXISTS (SELECT 1 FROM public.core_carry x WHERE x.at < now() - interval '1 day')
  UNION ALL SELECT 'lapse_sweep', 0, EXISTS (SELECT 1 FROM public.lapse_sweep x WHERE x.at < now() - interval '1 day')
  UNION ALL SELECT 'change_in', 0, EXISTS (SELECT 1 FROM public.change_in x WHERE x.at < now() - interval '1 day')
  UNION ALL SELECT 'change_default', 0, EXISTS (SELECT 1 FROM public.change_default) $$;
REVOKE ALL ON FUNCTION core_table_late() FROM PUBLIC;

-- The health report and the size rows, and the one role that may run them. core_verify reaches nothing else: no table, no other function,
-- one connection.
SET ROLE core_owner;

CREATE SCHEMA core_report;
REVOKE ALL ON SCHEMA core_report FROM PUBLIC;
-- The kind of a record as the report may name it: a kind the core's own code writes, or one a package puts in force for everyone (the
-- scope "all", where only an operator puts a setup in force and whose kinds every signed-in person may read already), spelled as a type
-- name. A kind somebody put in force on themselves, a group or a collection, and any other text a body calls its kind, is counted as
-- 'other', so no word a person wrote becomes a name in the report.
CREATE FUNCTION core_report.kind_name(k text) RETURNS text LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN k IS NULL OR k = '' THEN 'none'
              WHEN k ~ '^[A-Z][A-Za-z0-9]{0,47}$' AND (k = ANY ('{Budget,Chain,Clock,Collection,Credential,DeleteQueue,Erased,FastDelete,Friction,
                   GlobalDeclaration,Grant,Group,Identity,Invites,Keeper,Kind,Landing,Limits,Person,PersonIdentity,Setup,SigninPairs,StreamPlace,
                   Tool,Work}'::text[])
                   OR EXISTS (SELECT 1 FROM public.landed_kind l WHERE l.kname = k AND l.scope = '00000000-0000-0000-0000-000000000001')) THEN k
              ELSE 'other' END
$$;

-- The class of what wrote a fact, from its source: a closed list, never the source's own text, which may hold an id or a URI.
CREATE FUNCTION core_report.writer_class(source text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN source = 'core' THEN 'core'
              WHEN source IN ('erase', 'core:erase') THEN 'erase'
              WHEN left(source, 5) = 'core:' THEN 'core'
              WHEN left(source, 11) = 'automation:' THEN 'automation'
              WHEN left(source, 7) = 'broker:' OR source = 'connections' THEN 'connection'
              WHEN left(source, 4) = 'mcp:' THEN 'tool'
              WHEN source IN ('signin', 'sign', 'confirm', 'confirm door') THEN 'signin'
              WHEN source IN ('consent', 'consent-used', 'consent_used') THEN 'consent'
              WHEN source = 'grant-sight' THEN 'sight'
              WHEN source IN ('worker', 'queue', 'clock') THEN source
              WHEN source = '' THEN 'none'
              ELSE 'other' END
$$;

-- How many rows a table holds, by the statistics; a table never analysed is taken at 100 rows a page, so a cap still holds on it.
CREATE FUNCTION core_report.rows_about(t regclass) RETURNS numeric LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT CASE WHEN c.reltuples >= 0 THEN c.reltuples::numeric ELSE pg_relation_size(c.oid) / current_setting('block_size')::numeric * 100 END
    FROM pg_class c WHERE c.oid = t
$$;

-- The numbers by which the base points at its own faults (blocks per statement need pg_stat_statements, the days until the disk is full
-- need what the server does not know: neither is given here), from the server's statistics since they were last reset. Each reads one
-- catalogue view, bounded by the number of tables, indexes, logins or connections, never by the number of records.
--   1 rows written in all tables for each record made          pg_stat_user_tables: inserts in all, over the inserts of node
--   3 entries read per use of an index (the most of any), and indexes not used for a day   pg_stat_user_indexes (PostgreSQL 16 on)
--   4 tables written and not read for a day                     pg_stat_user_tables (PostgreSQL 16 on)
--   5 tables that hold rows past their term                     core_table_late (operating/report.sql)
--   7 connections taken, in percent of the most                 pg_stat_activity over max_connections
--   8 logins without a limit on a lock's wait                   pg_roles and pg_db_role_setting
CREATE FUNCTION core_report.health() RETURNS TABLE (n text, v bigint) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'core_health_rows_written_per_record_count', (sum(t.n_tup_ins) / greatest(1, sum(t.n_tup_ins) FILTER (WHERE t.relname = 'node')))::bigint
    FROM pg_stat_user_tables t WHERE t.schemaname = 'public'
  UNION ALL SELECT 'core_health_index_entries_per_use_most_count', coalesce(max(i.idx_tup_read / greatest(i.idx_scan, 1)), 0)::bigint
    FROM pg_stat_user_indexes i WHERE i.schemaname = 'public'
  UNION ALL SELECT 'core_health_indexes_unused_a_day_count', count(*)
    FROM pg_stat_user_indexes i WHERE i.schemaname = 'public' AND (i.last_idx_scan IS NULL OR i.last_idx_scan < now() - interval '1 day')
  UNION ALL SELECT 'core_health_tables_written_unread_a_day_count', count(*)
    FROM pg_stat_user_tables t WHERE t.schemaname = 'public' AND t.n_tup_ins + t.n_tup_upd > 0
     AND coalesce(greatest(t.last_seq_scan, t.last_idx_scan), '-infinity') < now() - interval '1 day'
  UNION ALL SELECT 'core_health_tables_past_term_count', count(*) FROM public.core_table_late() l WHERE l.late
  UNION ALL SELECT 'core_health_connections_taken_percent_count',
    (100 * (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend') / current_setting('max_connections')::int)::bigint
  UNION ALL SELECT 'core_health_logins_without_lock_limit_count', count(*) FROM pg_roles r
   WHERE r.rolcanlogin AND NOT EXISTS (SELECT 1 FROM pg_db_role_setting d WHERE d.setrole = r.oid
                                          AND EXISTS (SELECT 1 FROM unnest(d.setconfig) c WHERE c LIKE 'lock_timeout=%'))
$$;
REVOKE ALL ON FUNCTION core_report.health() FROM PUBLIC;

-- What the database holds, as names and numbers, each name ending in _count. Called by core_verify on its own, under a statement time limit
-- (shared/deploy/run/sizes); verify_report does not call it.
--   bytes     each table and index of the core, and the database
--   class     bytes and the statistics' rows of each class of core_table_class() (operating/classes.sql); a table with no row there is 'none'
--   records   records by kind, live and ended apart, exactly, from the head of each record (node_now)
--   runs      runs a day for the last seven days, counted exactly in run
--   facts     facts by the class of their writer, from a sample of about 2,000 pages, scaled (_sampled_count)
--   health    the numbers by which the base points at its own faults (below, each with its bound)
--   dead      rows waiting for vacuum, the statistics' own estimate (_estimated_count)
-- Each part is bounded before it starts: records, runs and the heads the search part reads have a cap in rows or pages, a lock is waited for
-- at most lock_timeout, and no part starts once the report has run its budget. A part that is left out says why, in
-- core_<part>_not_seen_<why>_count = 1: lock (its lock was not had in time), cap, budget, time (the caller's
-- statement time limit ended it; every part after it is left out too), fault_<sqlstate> (any other error, by its code). The other parts still come.
CREATE FUNCTION core_report.size_rows() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET lock_timeout = '200ms' AS $$
DECLARE
  began  timestamptz := clock_timestamp();
  budget constant interval := '20 seconds';
  pages  constant numeric := 2000;          -- the sample of facts, in pages
  cap    constant numeric := 5000000;       -- records and runs counted exactly up to this many rows
  part text; why text; ns text[]; vs bigint[]; pct numeric; late boolean := false;
BEGIN
  FOREACH part IN ARRAY ARRAY['bytes', 'class', 'records', 'runs', 'facts', 'health', 'dead'] LOOP
    ns := NULL; vs := NULL; why := NULL;
    IF late THEN why := 'time';
    ELSIF clock_timestamp() - began > budget THEN why := 'budget';
    ELSIF part = 'records' AND core_report.rows_about('public.node_now') > cap THEN why := 'cap';
    ELSIF part = 'runs' AND core_report.rows_about('public.run') > cap THEN why := 'cap';
    END IF;
    IF why IS NULL THEN
      BEGIN
        CASE part
        WHEN 'bytes' THEN
          SELECT array_agg(x.n ORDER BY x.n), array_agg(x.b ORDER BY x.n) INTO ns, vs FROM (
            SELECT 'core_bytes_database_count' AS n, pg_database_size(current_database()) AS b
            UNION ALL
            SELECT format('core_bytes_%s_%s_count', CASE WHEN c.relkind = 'i' THEN 'index' ELSE 'table' END, c.relname),
                   CASE WHEN c.relkind = 'i' THEN pg_relation_size(c.oid) ELSE pg_table_size(c.oid) END
              FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
             WHERE s.nspname = 'public' AND c.relkind IN ('r', 'i', 'm')) x;
        WHEN 'class' THEN
          SELECT array_agg(y.n ORDER BY y.n), array_agg(y.v ORDER BY y.n) INTO ns, vs FROM (
            SELECT format('core_class_%s_bytes_count', x.cl) AS n, sum(x.b)::bigint AS v FROM (
              SELECT coalesce(k.class, 'none') AS cl, pg_total_relation_size(c.oid) AS b, greatest(c.reltuples, 0) AS r
                FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace     -- a partition counts under the table it is a piece of
                LEFT JOIN public.core_table_class() k ON k.name = coalesce(pg_partition_root(c.oid), c.oid)::regclass::text
               WHERE s.nspname = 'public' AND c.relkind = 'r') x GROUP BY x.cl
            UNION ALL
            SELECT format('core_class_%s_rows_estimated_count', x.cl), sum(x.r)::bigint FROM (
              SELECT coalesce(k.class, 'none') AS cl, greatest(c.reltuples, 0) AS r
                FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
                LEFT JOIN public.core_table_class() k ON k.name = coalesce(pg_partition_root(c.oid), c.oid)::regclass::text
               WHERE s.nspname = 'public' AND c.relkind = 'r') x GROUP BY x.cl) y;
        WHEN 'records' THEN
          SELECT array_agg(format('core_records_%s_%s_count', y.k, y.state) ORDER BY y.k, y.state), array_agg(y.c ORDER BY y.k, y.state) INTO ns, vs FROM (
            SELECT core_report.kind_name(x.kind) AS k, x.state, sum(x.c)::bigint AS c FROM (
              SELECT h.kind, CASE WHEN e.node IS NULL THEN 'live' ELSE 'ended' END AS state, count(*) AS c
                FROM public.node_now h LEFT JOIN public.node_end e ON e.node = h.node GROUP BY 1, 2) x
             GROUP BY 1, 2) y;
        WHEN 'runs' THEN
          SELECT array_agg(format('core_runs_day_%s_count', d.i) ORDER BY d.i), array_agg(coalesce(r.c, 0) ORDER BY d.i) INTO ns, vs
            FROM generate_series(0, 6) d(i)
            LEFT JOIN (SELECT (current_date - x.at::date) AS i, count(*) AS c FROM public.run x
                        WHERE x.at >= current_date - 6 GROUP BY 1) r ON r.i = d.i;
        WHEN 'facts' THEN
          pct := least(100, pages * 100 / greatest(1, pg_relation_size('public.fact') / current_setting('block_size')::numeric));
          SELECT array_agg(format('core_facts_by_%s_sampled_count', y.w) ORDER BY y.w), array_agg(y.c ORDER BY y.w) INTO ns, vs FROM (
            SELECT core_report.writer_class(x.source) AS w, round(sum(x.c) * 100 / pct)::bigint AS c FROM (
              SELECT f.source, count(*) AS c FROM public.fact f TABLESAMPLE SYSTEM (pct) GROUP BY 1) x
             GROUP BY 1) y;
        WHEN 'health' THEN
          SELECT array_agg(h.n ORDER BY h.n), array_agg(h.v ORDER BY h.n) INTO ns, vs FROM core_report.health() h;
        WHEN 'dead' THEN
          SELECT array_agg(format('core_dead_%s_estimated_count', c.relname) ORDER BY c.relname), array_agg(pg_stat_get_dead_tuples(c.oid) ORDER BY c.relname)
            INTO ns, vs
            FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
           WHERE s.nspname = 'public' AND c.relkind IN ('r', 'm');
        END CASE;
      EXCEPTION
        WHEN lock_not_available THEN why := 'lock';
        WHEN query_canceled THEN why := 'time'; late := true;   -- the caller's limit: the timer does not start again, so nothing after it runs
        WHEN OTHERS THEN why := 'fault_' || lower(SQLSTATE);   -- the error's code names it: a bug and a missing extension differ
      END;
    END IF;
    IF why IS NOT NULL THEN ns := ARRAY[format('core_%s_not_seen_%s_count', part, why)]; vs := ARRAY[1::bigint]; END IF;
    RETURN QUERY SELECT u.n, u.v FROM unnest(ns, vs) u(n, v);
  END LOOP;
END$$;
REVOKE ALL ON FUNCTION core_report.size_rows(), core_report.kind_name(text), core_report.writer_class(text), core_report.rows_about(regclass) FROM PUBLIC;

-- Every _check function of the core but those that compare a whole table with the truth (the made tables', the orphans', the open
-- queue's and the schedules': the carry asks them), with how many faults each finds; then the counts that are no fault. Bounded as size_rows is: a
-- check waits at most lock_timeout for a lock, and none starts once the report has run its budget. A check left out says why, as
-- <check>_not_seen_<lock|budget|time>, 1 fault; after the login's statement limit (time) nothing more runs.
CREATE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET lock_timeout = '200ms' AS $$
DECLARE f text; q text; n bigint; began timestamptz := clock_timestamp(); budget constant interval := '60 seconds'; late boolean := false;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0
              AND 'public.' || p.proname NOT IN (SELECT public.core_made_fn(m.name, 'check') FROM public.core_made() m)
              AND p.proname NOT IN ('core_orphans_check', 'core_queue_open_check', 'core_run_due_check') ORDER BY 1 LOOP
    IF late THEN name := f || '_not_seen_time'; faults := 1; RETURN NEXT; CONTINUE; END IF;
    IF clock_timestamp() - began > budget THEN name := f || '_not_seen_budget'; faults := 1; RETURN NEXT; CONTINUE; END IF;
    BEGIN
      EXECUTE format('SELECT public.%I()', f) INTO n;
      name := f; faults := n;
    EXCEPTION WHEN lock_not_available THEN name := f || '_not_seen_lock'; faults := 1;
              WHEN query_canceled THEN name := f || '_not_seen_time'; faults := 1; late := true;   -- the login's statement limit: the rest is skipped
              WHEN OTHERS THEN name := f || '_fault_' || lower(SQLSTATE); faults := 1;              -- a check that errs is a fault, and the rest run
    END;
    RETURN NEXT;
  END LOOP;
  -- then the counts that are no fault, each a query of its own under the same budget and lock limit
  FOR f, q IN SELECT * FROM (VALUES
      -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 when on
      ('synchronous_commit', $q$SELECT CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
                                WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END$q$),
      -- live grants an ended identity gave
      ('core_ended_grants', 'SELECT count(*) FROM public.core_ended_grants()'),
      -- people who signed in by the open sign-up, by their budget records; no id
      ('core_open_people_count', $q$SELECT count(*) FROM public.record_head h JOIN public.node n ON n.id = h.node
                                    WHERE h.kind = 'Budget' AND n.id = public.core_key_id_of(public.core_operator(), 'node-budget:' || (public.b2_json(n.body)->>'of'))$q$),
      -- records an erase left that nobody may change for good, and of them those read only by rights that end
      ('core_stranded_count', 'SELECT x.locked FROM public.core_stranded() x'),
      ('core_stranded_timed_count', 'SELECT x.timed FROM public.core_stranded() x'),
      -- people deleted before their delete took their sign-in's record too; it still holds the verified email
      ('core_deleted_sign_ins', $q$SELECT count(*) FROM (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase') g
                                   WHERE EXISTS (SELECT 1 FROM public.fact v WHERE v.node = public.core_key_id_of(public.core_operator(), 'identity:' || g.node)
                                                    AND v.source = 'signin' AND v.body->>'kind' = 'verified_email')$q$),
      -- places of makers an erase took that a living holder of change could take
      ('core_creator_count', 'SELECT public.core_creator_count()'),
      -- rights a declaration gave that still stand and that no declaration names now
      ('core_declared_left_count', 'SELECT public.core_declared_left_count()'),
      -- see links that outlive their Grant
      ('core_sight_left_count', 'SELECT count(*) FROM public.core_sight_left()'),
      -- tables that hold rows past their term: above 0 for hours, the upkeep does not run or cannot keep up
      ('core_table_late_count', 'SELECT count(*) FROM public.core_table_late() t WHERE t.late'),
      -- readers' places in the change stream that hold nothing: stood still past its term, or hold no position (reading/stream.sql)
      ('core_change_places_ignored_count', 'SELECT public.core_change_places_ignored()'),
      -- outside events kept whole while a run holds them, and those no automation took that are past their term
      ('core_events_held_count', $q$SELECT count(*) FROM public.fact f WHERE left(f.source, 7) = 'broker:' AND f.body->>'kind' = 'hook'
                                    AND NOT f.body ? 'ended' AND public.core_event_held(f.id)$q$),
      ('core_events_untaken_late_count', $q$SELECT count(*) FROM public.fact f WHERE left(f.source, 7) = 'broker:' AND f.body->>'kind' = 'hook'
                                    AND NOT f.body ? 'ended' AND f.by = public.core_rule_connections() AND NOT public.core_event_held(f.id)
                                    AND f.at < now() - make_interval(days => coalesce(public.core_keep_days('events_keep_days'), 36500) + 1)$q$)
    ) v(f, q) LOOP
    name := f; faults := NULL;
    IF late THEN name := f || '_not_seen_time'; faults := 1;
    ELSIF clock_timestamp() - began > budget THEN name := f || '_not_seen_budget'; faults := 1;
    ELSE
      BEGIN
        EXECUTE q INTO faults;
      EXCEPTION WHEN lock_not_available THEN name := f || '_not_seen_lock'; faults := 1;
                WHEN query_canceled THEN name := f || '_not_seen_time'; faults := 1; late := true;
      END;
    END IF;
    RETURN NEXT;
  END LOOP;
END$$;

GRANT USAGE ON SCHEMA core_report TO core_verify;
GRANT EXECUTE ON FUNCTION core_report.verify_report(), core_report.size_rows() TO core_verify;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO core_verify', current_database()); END $$;
