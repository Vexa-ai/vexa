-- The way back of step 157: the writers take the fill's lock again, the functions of step 156, and the columns dropped. Taken while the
-- fill runs, the deltas of records after its cursor would be counted twice: take it once the counts are exact, or count again
-- (core_life_fill_more counts from the start when life_count_fill is deleted). Nothing else was changed by 154.
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_life_counted_upto() RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  PERFORM pg_advisory_xact_lock_shared(hashtext('life_count_fill'));
  IF public.core_life_filled() THEN RETURN 'ffffffff-ffff-ffff-ffff-ffffffffffff'; END IF;
  RETURN (SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill');
END$$;

CREATE OR REPLACE FUNCTION core_life_fill_lock() RETURNS boolean LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION life_count_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_life_fold() RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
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

CREATE OR REPLACE FUNCTION core_life_count_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH upto AS (SELECT CASE WHEN public.core_life_filled() THEN NULL
                            ELSE coalesce((SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill'),
                                          '00000000-0000-0000-0000-000000000000') END AS u),
       kept AS (SELECT x.kind, x.state, sum(x.n) AS n FROM (SELECT c.kind, c.state, c.n FROM public.life_count c
                  UNION ALL SELECT d.kind, d.state, d.d FROM public.life_delta d) x GROUP BY 1, 2 HAVING sum(x.n) <> 0),
       seen AS (SELECT core_report.kind_name(w.kind) AS kind, w.state, count(*) AS n FROM public.node_now w, upto
                 WHERE upto.u IS NULL OR w.node <= upto.u GROUP BY 1, 2)
  SELECT count(*) FROM kept k FULL JOIN seen s ON s.kind = k.kind AND s.state = k.state WHERE k.n IS DISTINCT FROM s.n
$$;

CREATE OR REPLACE FUNCTION core_report.life_report() RETURNS TABLE (kind text, live bigint, ended bigint, made_7d bigint, exact boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.kind, sum(x.n) FILTER (WHERE x.state = 1)::bigint, sum(x.n) FILTER (WHERE x.state = 4)::bigint,
         sum(x.made)::bigint, public.core_life_exact()
    FROM (SELECT c.kind, c.state, c.n, 0 AS made FROM public.life_count c
          UNION ALL SELECT d.kind, d.state, d.d, CASE WHEN d.day > current_date - 7 THEN d.made ELSE 0 END FROM public.life_delta d
           WHERE d.id > coalesce((SELECT (s.value->>'upto')::bigint FROM public.core_setting s WHERE s.key = 'life_count_folded'), 0)
          UNION ALL SELECT y.kind, 0, 0, y.made FROM public.life_day y WHERE y.day > current_date - 7) x
   GROUP BY 1 ORDER BY 1
$$;

DROP INDEX life_delta_tx;
ALTER TABLE life_delta DROP COLUMN tx;
ALTER TABLE life_delta DROP COLUMN node;
