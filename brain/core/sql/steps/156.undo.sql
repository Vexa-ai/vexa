-- The way back of step 156: the counts, their triggers and functions and the report functions dropped, the fill's settings taken out,
-- and the classes of tables, the size rows and the drain as step 155 left them. Nothing else was changed by 153.
SET ROLE core_owner;

DROP TRIGGER life_count_i ON node_now;
DROP TRIGGER life_count_d ON node_now;
DROP TRIGGER life_count_u ON node_now;
DROP FUNCTION core_report.life_report();
DROP FUNCTION core_report.table_report();
DROP FUNCTION core_report.kind_terms();
DROP FUNCTION core_life_count_check();
DROP FUNCTION core_life_fill_more(numeric);
DROP FUNCTION core_life_fold();
DROP FUNCTION core_life_fill_lock();
DROP FUNCTION life_count_keep();
DROP FUNCTION core_life_counted_upto();
DROP FUNCTION core_life_kinds();
DROP FUNCTION core_life_exact();
DROP FUNCTION core_life_filled();
DROP TABLE life_delta, life_day, life_count;
DELETE FROM core_setting WHERE key IN ('life_count_fill', 'life_count_filled', 'life_count_folded');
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
