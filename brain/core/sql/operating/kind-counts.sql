-- How many records of each kind there are, live and ended, and how many were made each day, so the report reads a few rows a kind and
-- never a whole table. A kind is counted under its name only when the core writes it or a package puts it in force for everyone
-- (core_report.kind_name); every other text a body calls its kind is counted as 'other', so the counts are as many as those kinds.
-- Writers only add rows: every statement on node_now (records/life.sql) inserts what it changed into life_delta, so no writer waits for
-- another. The drain folds the deltas into life_count and life_day, one fold at a time, in key order. The report reads the counts and the
-- deltas after the last fold. For a database with records older than these tables, a fill walks node_now in batches behind a cursor, and
-- the writers count only what the cursor has passed, so the two never count a record twice or miss one. When the kinds in force for
-- everyone change, the drain counts again from the start.
-- Nothing reads these tables but the functions here: they have no policy and the application has no right on them.
SET ROLE core_owner;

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
INSERT INTO core_setting (key, value) VALUES ('life_count_filled', 'true');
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
CREATE FUNCTION core_life_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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
