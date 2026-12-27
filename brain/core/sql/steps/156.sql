-- What         counts of records by kind and state, and of records made each day: writers add delta rows of what node_now changed, the
--              drain folds them and fills the counts for the records already there; core_report.life_report(), table_report() and
--              kind_terms() for the health report's role; the health report's count of records reads the counts once they are exact
-- Rows         three new tables; the fill's cursor is written to core_setting by the fill, not by this step. node, link, fact and node_now are
--              not rewritten
-- Access       nobody gains or loses a right to a record: the new tables have no policy and no right for the application; core_verify may
--              call the three report functions, which give names of kinds the core writes or a package puts in force for everyone, and
--              numbers; no id, no other kind's name
-- Way back     steps/156.undo.sql: the triggers, functions and tables dropped, the classes, the size rows and the drain of step 155 put back
-- from_sql: c6d640fae49e2e37
-- compat_min: 56
-- locks_shared: node_now
SET ROLE core_owner;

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
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again')         -- made from the queue's facts
  ) t(name, class, ends) $$;

CREATE TABLE life_count (kind text NOT NULL, state smallint NOT NULL, n bigint NOT NULL, PRIMARY KEY (kind, state));
CREATE TABLE life_day (kind text NOT NULL, day date NOT NULL, made bigint NOT NULL, PRIMARY KEY (kind, day));   -- kept 40 days
CREATE TABLE life_delta (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, kind text NOT NULL, state smallint NOT NULL,
  d bigint NOT NULL, made bigint NOT NULL DEFAULT 0, day date NOT NULL DEFAULT current_date);
REVOKE ALL ON life_count, life_day, life_delta FROM PUBLIC;
ALTER TABLE life_count ENABLE ROW LEVEL SECURITY; ALTER TABLE life_count FORCE ROW LEVEL SECURITY;   -- no policy: only the owner's functions
ALTER TABLE life_day ENABLE ROW LEVEL SECURITY;   ALTER TABLE life_day FORCE ROW LEVEL SECURITY;
ALTER TABLE life_delta ENABLE ROW LEVEL SECURITY; ALTER TABLE life_delta FORCE ROW LEVEL SECURITY;

-- life_count_fill: {"after": the last record counted, "kinds": the kinds in force for everyone it counts by}; life_count_folded: {"upto":
-- the last delta folded}. A database made new has nothing to fill.
-- A database with records has neither setting: its fill begins with its first call.
CREATE FUNCTION core_life_filled() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'life_count_filled') $$;
-- The counts say every record once both this fill and node_now's are done: until then the health report counts the heads as before.
CREATE FUNCTION core_life_exact() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT public.core_life_filled() AND public.core_now_filled() $$;
CREATE FUNCTION core_life_kinds() RETURNS jsonb LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce(jsonb_agg(l.kname ORDER BY l.kname), '[]') FROM public.landed_kind l WHERE l.scope = '00000000-0000-0000-0000-000000000001' $$;

-- The records a writer counts: all once the fill is done; before, only those the cursor has passed. A writer holds the fill's lock shared
-- to its commit and the fill holds it alone, so a batch and a write never pass each other unseen; whether the fill is done is read after
-- the lock, so a write that waited for the fill's last batch is counted.
CREATE FUNCTION core_life_counted_upto() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(hashtext('life_count_fill'));
  IF public.core_life_filled() THEN RETURN 'ffffffff-ffff-ffff-ffff-ffffffffffff'; END IF;
  RETURN (SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill');
END$$;

-- What a statement on node_now changed: +n for rows that came, -n for rows that went, one delta row for each kind and state.
CREATE FUNCTION life_count_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE upto uuid := public.core_life_counted_upto();
BEGIN
  IF upto IS NULL THEN RETURN NULL; END IF;
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.life_delta (kind, state, d, made)
      SELECT core_report.kind_name(n.kind), n.state, count(*), count(*) FROM came n WHERE n.node <= upto GROUP BY 1, 2;
  ELSIF TG_OP = 'DELETE' THEN
    INSERT INTO public.life_delta (kind, state, d)
      SELECT core_report.kind_name(o.kind), o.state, -count(*) FROM went o WHERE o.node <= upto GROUP BY 1, 2;
  ELSE
    INSERT INTO public.life_delta (kind, state, d)
      SELECT x.k, x.s, sum(x.d) FROM (
        SELECT core_report.kind_name(o.kind) AS k, o.state AS s, -1 AS d FROM went o JOIN came n USING (node)
         WHERE o.node <= upto AND (o.kind, o.state) IS DISTINCT FROM (n.kind, n.state)
        UNION ALL
        SELECT core_report.kind_name(n.kind), n.state, 1 FROM went o JOIN came n USING (node)
         WHERE o.node <= upto AND (o.kind, o.state) IS DISTINCT FROM (n.kind, n.state)) x
       GROUP BY 1, 2 HAVING sum(x.d) <> 0;
  END IF;
  RETURN NULL;
END$$;
CREATE TRIGGER life_count_i AFTER INSERT ON node_now REFERENCING NEW TABLE AS came FOR EACH STATEMENT EXECUTE FUNCTION life_count_keep();
CREATE TRIGGER life_count_d AFTER DELETE ON node_now REFERENCING OLD TABLE AS went FOR EACH STATEMENT EXECUTE FUNCTION life_count_keep();
CREATE TRIGGER life_count_u AFTER UPDATE ON node_now REFERENCING OLD TABLE AS went NEW TABLE AS came FOR EACH STATEMENT
  EXECUTE FUNCTION life_count_keep();

-- The fill's lock, alone, waiting at most 50 ms: a writer is never held longer behind a fill that waits. False when not had.
CREATE FUNCTION core_life_fill_lock() RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE was text := current_setting('lock_timeout');
BEGIN
  PERFORM set_config('lock_timeout', '50ms', true);
  BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('life_count_fill'));
  EXCEPTION WHEN lock_not_available THEN
    PERFORM set_config('lock_timeout', was, true); RETURN false;
  END;
  PERFORM set_config('lock_timeout', was, true); RETURN true;
END$$;

-- ---- One turn of the drain, for about ms milliseconds: count again from the start when the kinds in force for everyone changed, fill
-- 1,000 records a batch in id order, then fold. Returns the records counted.
CREATE OR REPLACE FUNCTION core_life_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; after uuid; next uuid;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF NOT public.core_now_filled() THEN RETURN 0; END IF;   -- it walks node_now: until record state is filled it would count too few
  IF public.core_life_filled() AND (SELECT s.value->'kinds' FROM public.core_setting s WHERE s.key = 'life_count_fill')
                                   IS NOT DISTINCT FROM public.core_life_kinds() THEN
    PERFORM public.core_life_fold(); RETURN 0;
  END IF;
  IF NOT public.core_life_fill_lock() THEN RETURN 0; END IF;        -- a writer holds it: the next turn goes on
  IF (SELECT s.value->'kinds' FROM public.core_setting s WHERE s.key = 'life_count_fill') IS DISTINCT FROM public.core_life_kinds() THEN
    DELETE FROM public.life_delta; DELETE FROM public.life_count; DELETE FROM public.life_day;
    DELETE FROM public.core_setting WHERE key IN ('life_count_filled', 'life_count_folded');
    INSERT INTO public.core_setting (key, value) VALUES ('life_count_fill', jsonb_build_object('after', NULL, 'kinds', public.core_life_kinds()))
      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  END IF;
  after := (SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill');
  WHILE NOT public.core_life_filled() LOOP
    SELECT (array_agg(b.node ORDER BY b.node DESC))[1], count(*) INTO next, i
      FROM (SELECT w.node FROM public.node_now w WHERE after IS NULL OR w.node > after ORDER BY w.node LIMIT 1000) b;
    IF i = 0 THEN
      INSERT INTO public.core_setting (key, value) VALUES ('life_count_filled', 'true') ON CONFLICT (key) DO NOTHING;
      EXIT;
    END IF;
    INSERT INTO public.life_delta (kind, state, d)
      SELECT core_report.kind_name(w.kind), w.state, count(*) FROM public.node_now w
       WHERE (after IS NULL OR w.node > after) AND w.node <= next GROUP BY 1, 2;
    UPDATE public.core_setting SET value = value || jsonb_build_object('after', next) WHERE key = 'life_count_fill';
    c := c + i; after := next;
    EXIT WHEN extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms;
  END LOOP;
  PERFORM public.core_life_fold();
  RETURN c;
END$$;

-- The deltas up to the newest one seen, into the counts in key order; counts at zero and days older than 40 go. One fold at a time.
CREATE FUNCTION core_life_fold() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE m bigint; c bigint;
BEGIN
  IF NOT pg_try_advisory_xact_lock(hashtext('life_count_fold')) THEN RETURN 0; END IF;
  m := (SELECT max(id) FROM public.life_delta);
  IF m IS NULL THEN RETURN 0; END IF;
  WITH g AS (DELETE FROM public.life_delta x WHERE x.id <= m RETURNING x.kind, x.state, x.d, x.made, x.day),
       n AS (INSERT INTO public.life_count AS t (kind, state, n) SELECT g.kind, g.state, sum(g.d) FROM g GROUP BY 1, 2 ORDER BY 1, 2
             ON CONFLICT (kind, state) DO UPDATE SET n = t.n + EXCLUDED.n),
       y AS (INSERT INTO public.life_day AS t (kind, day, made) SELECT g.kind, g.day, sum(g.made) FROM g WHERE g.made <> 0 GROUP BY 1, 2 ORDER BY 1, 2
             ON CONFLICT (kind, day) DO UPDATE SET made = t.made + EXCLUDED.made)
  SELECT count(*) INTO c FROM g;
  DELETE FROM public.life_count t WHERE t.n = 0;
  DELETE FROM public.life_day t WHERE t.day < current_date - 40;
  INSERT INTO public.core_setting (key, value) VALUES ('life_count_folded', jsonb_build_object('upto', m))
    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  RETURN c;
END$$;

-- ---- The counts and the deltas against node_now, for the records the counts cover: how many kinds and states differ
CREATE FUNCTION core_life_count_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH upto AS (SELECT CASE WHEN public.core_life_filled() THEN NULL
                            ELSE coalesce((SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill'),
                                          '00000000-0000-0000-0000-000000000000') END AS u),
       kept AS (SELECT x.kind, x.state, sum(x.n) AS n FROM (SELECT c.kind, c.state, c.n FROM public.life_count c
                  UNION ALL SELECT d.kind, d.state, d.d FROM public.life_delta d) x GROUP BY 1, 2 HAVING sum(x.n) <> 0),
       seen AS (SELECT core_report.kind_name(w.kind) AS kind, w.state, count(*) AS n FROM public.node_now w, upto
                 WHERE upto.u IS NULL OR w.node <= upto.u GROUP BY 1, 2)
  SELECT count(*) FROM kept k FULL JOIN seen s ON s.kind = k.kind AND s.state = k.state WHERE k.n IS DISTINCT FROM s.n
$$;

-- ---- The report: names of kinds and numbers, no id and no text of a record. Records are exact once both fills are done, but for the
-- writes still open when the last fold began; made_7d counts the days the counts have kept, at most seven. The deltas after the last fold
-- are read by their key. Tables come from the statistics: estimates.
CREATE FUNCTION core_report.life_report() RETURNS TABLE (kind text, live bigint, ended bigint, made_7d bigint, exact boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.kind, sum(x.n) FILTER (WHERE x.state = 1)::bigint, sum(x.n) FILTER (WHERE x.state = 4)::bigint,
         sum(x.made)::bigint, public.core_life_exact()
    FROM (SELECT c.kind, c.state, c.n, 0 AS made FROM public.life_count c
          UNION ALL SELECT d.kind, d.state, d.d, CASE WHEN d.day > current_date - 7 THEN d.made ELSE 0 END FROM public.life_delta d
           WHERE d.id > coalesce((SELECT (s.value->>'upto')::bigint FROM public.core_setting s WHERE s.key = 'life_count_folded'), 0)
          UNION ALL SELECT y.kind, 0, 0, y.made FROM public.life_day y WHERE y.day > current_date - 7) x
   GROUP BY 1 ORDER BY 1
$$;
-- Every table of the core: its class and how it ends (operating/classes.sql), its rows and bytes, and the rows put in and taken out since
-- the statistics began counting, with when that was.
CREATE FUNCTION core_report.table_report() RETURNS TABLE (name text, class text, ends text, rows_estimated bigint, bytes bigint,
  inserted bigint, deleted bigint, counted_since timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT c.relname::text, coalesce(k.class, 'none'), coalesce(k.ends, 'none'), greatest(c.reltuples, 0)::bigint, pg_total_relation_size(c.oid),
         pg_stat_get_tuples_inserted(c.oid), pg_stat_get_tuples_deleted(c.oid),
         (SELECT d.stats_reset FROM pg_stat_database d WHERE d.datname = current_database())
    FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace LEFT JOIN public.core_table_class() k ON k.name = c.relname
   WHERE s.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition
   ORDER BY 1
$$;
-- The terms a kind's Type states for its records, for the kinds in force for everyone only, read only: nothing acts on them yet. A Type that states none, or a kind no Type
-- declares, has the defaults: an ended record kept 30 days, the full text of 50 earlier revisions, stale after 180 days unused. A
-- term a Type states that is not a whole number from 0 to 36500 is shown as the default and counted in bad_terms.
CREATE FUNCTION core_report.kind_terms() RETURNS TABLE (kind text, ended_days int, earlier_texts int, stale_days int, stated boolean,
  bad_terms int) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH t AS (SELECT l.kname AS kind, l.spec->'terms' AS terms FROM public.landed_kind l WHERE l.scope = '00000000-0000-0000-0000-000000000001'),
       v AS (SELECT t.kind, t.terms, d.term, d.dflt, CASE WHEN jsonb_typeof(t.terms->d.term) = 'number' AND (t.terms->>d.term) ~ '^[0-9]{1,5}$'
                                                          AND (t.terms->>d.term)::int <= 36500 THEN (t.terms->>d.term)::int END AS val
               FROM t, (VALUES ('ended_days', 30), ('earlier_texts', 50), ('stale_days', 180)) d(term, dflt))
  SELECT v.kind, max(coalesce(v.val, v.dflt)) FILTER (WHERE v.term = 'ended_days'), max(coalesce(v.val, v.dflt)) FILTER (WHERE v.term = 'earlier_texts'),
         max(coalesce(v.val, v.dflt)) FILTER (WHERE v.term = 'stale_days'), coalesce(bool_or(jsonb_typeof(v.terms) = 'object'), false),
         (count(*) FILTER (WHERE v.terms ? v.term AND v.val IS NULL))::int
    FROM v GROUP BY 1 ORDER BY 1
$$;
REVOKE ALL ON FUNCTION core_report.life_report(), core_report.table_report(), core_report.kind_terms() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_report.life_report(), core_report.table_report(), core_report.kind_terms() TO core_verify;

CREATE OR REPLACE FUNCTION core_report.size_rows() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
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

CREATE OR REPLACE FUNCTION core_search_drain(lim int, ms int) RETURNS TABLE (nodes uuid[], queued bigint, oldest_s numeric) LANGUAGE plpgsql
SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); q numeric := abs(coalesce(ms, 0)); tm boolean := current_setting('core.timing', true) = 'on'; t1 timestamptz;
        mt numeric := 0; mi numeric := 0; pk uuid[]; pn uuid[]; r record; k uuid; ts text[]; got uuid[] := '{}';
BEGIN
  IF coalesce(lim, 0) >= 1 AND pg_try_advisory_xact_lock(20261205, 98) THEN
    IF NOT EXISTS (SELECT 1 FROM public.search_drain_at d WHERE d.at > now() - interval '5 seconds') THEN
      INSERT INTO public.search_drain_at (one, at) VALUES (true, now()) ON CONFLICT (one) DO UPDATE SET at = excluded.at;
    END IF;
    SELECT array_agg(q.key), array_agg(q.node) INTO pk, pn
      FROM (SELECT p.key, p.node FROM public.search_pending p ORDER BY p.at LIMIT lim) q
     WHERE pg_try_advisory_xact_lock(20261122, (hashtext(q.key::text || ':' || q.node::text) & 255));
    IF pk IS NOT NULL THEN
      <<nodes>>
      FOR r IN SELECT n.id, n.seq, n.body, n.by FROM public.node n WHERE n.id = ANY (pn) ORDER BY n.id FOR SHARE SKIP LOCKED LOOP
        t1 := clock_timestamp(); ts := public.core_kept_terms(r.body, r."by"); mt := mt + extract(epoch FROM clock_timestamp() - t1) * 1000;
        FOR k IN SELECT u.k FROM unnest(pk, pn) u(k, n) WHERE u.n = r.id LOOP
          t1 := clock_timestamp();
          DELETE FROM public.search_pending p WHERE p.key = k AND p.node = r.id;
          IF FOUND THEN
            got := got || r.id;
            IF EXISTS (SELECT 1 FROM public.link a WHERE a.src = k AND a.dst = r.id AND a.kind BETWEEN 2 AND 3)
               OR EXISTS (SELECT 1 FROM public.closure c WHERE c.node = r.id AND c.kind = 5 AND c.anc = k) THEN
              INSERT INTO public.search_idx (key, term, seq, node) SELECT k, t, r.seq, r.id FROM unnest(ts) t
                ON CONFLICT (key, term, node) DO NOTHING;
            END IF;
          END IF;
          mi := mi + extract(epoch FROM clock_timestamp() - t1) * 1000;
          EXIT nodes WHEN clock_timestamp() - t0 > q * interval '1 millisecond';
        END LOOP;
      END LOOP;
      IF clock_timestamp() - t0 <= q * interval '1 millisecond' THEN
        DELETE FROM public.search_pending p USING unnest(pk, pn) u(k, n)
         WHERE p.key = u.k AND p.node = u.n AND NOT EXISTS (SELECT 1 FROM public.node x WHERE x.id = u.n);
      END IF;
    END IF;
    IF pk IS NOT NULL THEN PERFORM public.core_statistics(); END IF;
    IF coalesce(ms, 0) >= 0 THEN   -- a negative ms drains the queue alone: the fills rest
    PERFORM public.core_head_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_order_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_consent_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_names_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_node_rev_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_now_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    PERFORM public.core_life_fill_more(greatest(coalesce(ms, 0), 0) - extract(epoch FROM clock_timestamp() - t0) * 1000);
    END IF;
    IF tm THEN
      PERFORM public.core_timing_add('core_search_drain.terms', mt);
      PERFORM public.core_timing_add('core_search_drain.insert', mi);
    END IF;
  END IF;
  RETURN QUERY SELECT ARRAY(SELECT DISTINCT u FROM unnest(got) u),
                      (SELECT count(*) FROM (SELECT 1 FROM public.search_pending LIMIT 10000) c),
                      (SELECT round(extract(epoch FROM now() - p.at)::numeric, 1) FROM public.search_pending p ORDER BY p.at LIMIT 1);
END$$;
