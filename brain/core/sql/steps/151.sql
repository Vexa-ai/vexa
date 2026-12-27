-- What         the classes of tables, core_table_class(): for every table of the core its class and how its rows end; and the size rows,
--              core_report.size_rows(): what the database holds as names and numbers, a call of its own for core_verify
-- Rows         no row is written, changed or deleted: the classes are constant rows of a function
-- Access       nobody gains or loses a right to a record. core_verify may call core_report.size_rows() beside its health report; it
--              names a kind only when the core writes it or a package puts it in force for everyone. The new functions are the owner's
--              alone
-- Way back     steps/151.undo.sql: the new functions dropped; the report of step 146 is untouched
-- from_sql: 3770ab8cbcd3f837
-- compat_min: 56
SET ROLE core_owner;

-- Its rows are constants: a step that adds a table replaces the whole function, so a step writes no row for it.
CREATE OR REPLACE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never')                   -- the stream a brain was last restored on
  ) t(name, class, ends) $$;
REVOKE ALL ON FUNCTION core_table_class() FROM PUBLIC;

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
--   records   records by kind, live and ended apart, counted exactly from the heads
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
    ELSIF part IN ('records', 'search') AND NOT public.core_heads_filled() THEN why := 'heads';
    ELSIF part = 'records' AND core_report.rows_about('public.node_head') > cap THEN why := 'cap';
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
          SELECT array_agg(format('core_records_%s_%s_count', y.k, y.state) ORDER BY y.k, y.state), array_agg(y.c ORDER BY y.k, y.state) INTO ns, vs FROM (
            SELECT core_report.kind_name(x.kind) AS k, x.state, sum(x.c)::bigint AS c FROM (
              SELECT h.kind, CASE WHEN e.node IS NULL THEN 'live' ELSE 'ended' END AS state, count(*) AS c
                FROM public.node_head h LEFT JOIN public.node_end e ON e.node = h.node GROUP BY 1, 2) x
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

GRANT EXECUTE ON FUNCTION core_report.size_rows() TO core_verify;
