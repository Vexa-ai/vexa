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

-- What the database holds, as names and numbers, each name ending in _count. Called by core_verify on its own, under a statement time limit
-- (shared/deploy/run/sizes); verify_report does not call it.
--   bytes     each table and index of the core, and the database
--   class     bytes and the statistics' rows of each class of core_table_class() (operating/classes.sql); a table with no row there is 'none'
--   records   records by kind, live and ended apart, exactly: from the counts the writers keep once those are filled, else from the heads
--   runs      runs a day for the last seven days, counted exactly in run
--   facts     facts by the class of their writer, from a sample of about 2,000 pages, scaled (_sampled_count)
--   search    search entries by the kind of their record, from a sample of about 500 pages met with node_head in one hash (_sampled_count)
--   dead      rows waiting for vacuum, the statistics' own estimate (_estimated_count)
-- Each part is bounded before it starts: records, runs and the heads the search part reads have a cap in rows or pages, a lock is waited for
-- at most lock_timeout, and no part starts once the report has run its budget. A part that is left out says why, in
-- core_<part>_not_seen_<why>_count = 1: lock (its lock was not had in time), cap, heads (the heads are not filled), budget, time (the caller's
-- statement time limit ended it; every part after it is left out too), fault (any other error). The other parts still come.
CREATE FUNCTION core_report.size_rows() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET lock_timeout = '200ms'
SET enable_nestloop = off   -- the sampled search entries meet node_head in one hash, not one key lookup each
AS $$
DECLARE
  began  timestamptz := clock_timestamp();
  budget constant interval := '20 seconds';
  pages  constant numeric := 2000;          -- the sample of facts, in pages
  spages constant numeric := 500;           -- the sample of search entries, in pages
  cap    constant numeric := 5000000;       -- records and runs counted exactly up to this many rows
  hcap   constant numeric := 250000;        -- the heads the search part reads whole, up to this many pages (2 GB)
  part text; why text; ns text[]; vs bigint[]; pct numeric; late boolean := false;
BEGIN
  FOREACH part IN ARRAY ARRAY['bytes', 'class', 'records', 'runs', 'facts', 'search', 'dead'] LOOP
    ns := NULL; vs := NULL; why := NULL;
    IF late THEN why := 'time';
    ELSIF clock_timestamp() - began > budget THEN why := 'budget';
    ELSIF part IN ('records', 'search') AND NOT public.core_heads_filled() AND NOT (part = 'records' AND public.core_life_exact()) THEN why := 'heads';
    ELSIF part = 'records' AND NOT public.core_life_exact() AND core_report.rows_about('public.node_head') > cap THEN why := 'cap';
    ELSIF part = 'runs' AND core_report.rows_about('public.run') > cap THEN why := 'cap';
    ELSIF part = 'search' AND pg_relation_size('public.node_head') / current_setting('block_size')::numeric > hcap THEN why := 'cap';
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
                FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace LEFT JOIN public.core_table_class() k ON k.name = c.relname
               WHERE s.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition) x GROUP BY x.cl
            UNION ALL
            SELECT format('core_class_%s_rows_estimated_count', x.cl), sum(x.r)::bigint FROM (
              SELECT coalesce(k.class, 'none') AS cl, greatest(c.reltuples, 0) AS r
                FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace LEFT JOIN public.core_table_class() k ON k.name = c.relname
               WHERE s.nspname = 'public' AND c.relkind = 'r') x GROUP BY x.cl) y;
        WHEN 'records' THEN
          IF public.core_life_exact() THEN       -- the counts the writers keep (operating/kind-counts.sql): a few rows a kind
            SELECT array_agg(format('core_records_%s_%s_count', y.k, y.state) ORDER BY y.k, y.state), array_agg(y.c ORDER BY y.k, y.state) INTO ns, vs
              FROM (SELECT r.kind AS k, 'live' AS state, r.live AS c FROM core_report.life_report() r WHERE r.live <> 0
                    UNION ALL SELECT r.kind, 'ended', r.ended FROM core_report.life_report() r WHERE r.ended <> 0) y;
          ELSE
          SELECT array_agg(format('core_records_%s_%s_count', y.k, y.state) ORDER BY y.k, y.state), array_agg(y.c ORDER BY y.k, y.state) INTO ns, vs FROM (
            SELECT core_report.kind_name(x.kind) AS k, x.state, sum(x.c)::bigint AS c FROM (
              SELECT h.kind, CASE WHEN e.node IS NULL THEN 'live' ELSE 'ended' END AS state, count(*) AS c
                FROM public.node_head h LEFT JOIN public.node_end e ON e.node = h.node GROUP BY 1, 2) x
             GROUP BY 1, 2) y;
          END IF;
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
        WHEN 'search' THEN
          pct := least(100, spages * 100 / greatest(1, pg_relation_size('public.search_idx') / current_setting('block_size')::numeric));
          SELECT array_agg(format('core_search_%s_sampled_count', y.k) ORDER BY y.k), array_agg(y.c ORDER BY y.k) INTO ns, vs FROM (
            SELECT core_report.kind_name(x.kind) AS k, round(sum(x.c) * 100 / pct)::bigint AS c FROM (
              SELECT h.kind, count(*) AS c FROM public.search_idx i TABLESAMPLE SYSTEM (pct) LEFT JOIN public.node_head h ON h.node = i.node
               GROUP BY 1) x
             GROUP BY 1) y;
        WHEN 'dead' THEN
          SELECT array_agg(format('core_dead_%s_estimated_count', c.relname) ORDER BY c.relname), array_agg(pg_stat_get_dead_tuples(c.oid) ORDER BY c.relname)
            INTO ns, vs
            FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace
           WHERE s.nspname = 'public' AND c.relkind IN ('r', 'm');
        END CASE;
      EXCEPTION
        WHEN lock_not_available THEN why := 'lock';
        WHEN query_canceled THEN why := 'time'; late := true;   -- the caller's limit: the timer does not start again, so nothing after it runs
        WHEN OTHERS THEN why := 'fault';
      END;
    END IF;
    IF why IS NOT NULL THEN ns := ARRAY[format('core_%s_not_seen_%s_count', part, why)]; vs := ARRAY[1::bigint]; END IF;
    RETURN QUERY SELECT u.n, u.v FROM unnest(ns, vs) u(n, v);
  END LOOP;
END$$;
REVOKE ALL ON FUNCTION core_report.size_rows(), core_report.kind_name(text), core_report.writer_class(text), core_report.rows_about(regclass) FROM PUBLIC;

-- Every _check function of the core, with how many faults each finds; then the counts that are no fault.
CREATE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint; m bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
  -- listed, not a fault: live grants an ended identity gave
  name := 'core_ended_grants'; faults := (SELECT count(*) FROM public.core_ended_grants()); RETURN NEXT;
  -- listed, not a fault: people deleted before their delete took their sign-in's record too; it still holds the verified email
  name := 'core_deleted_sign_ins'; faults := (SELECT count(*) FROM (SELECT DISTINCT e.node FROM public.fact e WHERE e.source = 'erase' AND e.body->>'op' = 'erase') g
     WHERE EXISTS (SELECT 1 FROM public.fact v WHERE v.node = public.core_key_id_of(public.core_operator(), 'identity:' || g.node)
                      AND v.source = 'signin' AND v.body->>'kind' = 'verified_email')); RETURN NEXT;
  -- a number, not a fault: how many people signed in by the open sign-up, by their budget records; no id
  name := 'core_open_people_count'; faults := (SELECT count(*) FROM public.record_head h JOIN public.node n ON n.id = h.node
     WHERE h.kind = 'Budget' AND n.id = public.core_key_id_of(public.core_operator(), 'node-budget:' || (public.b2_json(n.body)->>'of'))); RETURN NEXT;
  -- numbers, not faults: records an erase left that nobody may change for good, and of them those read only by rights that end
  SELECT x.locked, x.timed INTO n, m FROM public.core_stranded() x;
  name := 'core_stranded_count'; faults := n; RETURN NEXT;
  name := 'core_stranded_timed_count'; faults := m; RETURN NEXT;
  -- and what was given under rights that have run out since, and still stands
  name := 'core_lapse_count'; faults := public.core_lapse_count(); RETURN NEXT;
  -- a number, not a fault: places of makers an erase took that a living holder of change could take, for core_creator_repair
  name := 'core_creator_count'; faults := public.core_creator_count(); RETURN NEXT;
  -- a number, not a fault: rights a declaration gave that still stand and that no declaration names now. It reads the table of those rights
  name := 'core_declared_left_count'; faults := public.core_declared_left_count(); RETURN NEXT;
  -- a number, not a fault: permissions that are over while sight given through them still stands, for core_sight_left_repair. It reads the
  -- marks of such sight by their kind, and for each its newest mark, its link and its permission
  name := 'core_sight_left_count'; faults := (SELECT count(*) FROM public.core_sight_left()); RETURN NEXT;
  name := 'core_rights_holes'; faults := public.core_rights_holes(); RETURN NEXT;
END$$;

GRANT USAGE ON SCHEMA core_report TO core_verify;
GRANT EXECUTE ON FUNCTION core_report.verify_report(), core_report.size_rows() TO core_verify;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO core_verify', current_database()); END $$;
