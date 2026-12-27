-- What         the kind counts' fill no longer makes writers wait: a writer takes no lock of the fill and leaves a delta for each record
--              it changes; each batch of the fill counts its records and deletes, in the same statement, the deltas of them its
--              snapshot sees
-- Rows         no row is written, changed or deleted; life_delta gets two columns, empty on the rows it holds, and an index; the report
--              also reads the deltas of writes that were open at the last fold, so it is exact
-- Access       nobody gains or loses a right to a record: the same tables, no right for the application, the same report functions
-- Way back     steps/157.undo.sql: the functions of step 156 put back and the column dropped
-- from_sql: c6d640fae49e2e37
-- compat_min: 56
-- locks_alone: life_delta
SET ROLE core_owner;

ALTER TABLE life_delta ADD COLUMN node uuid;   -- the record a writer changed; NULL for a delta of the fill
ALTER TABLE life_delta ADD COLUMN tx xid8;
ALTER TABLE life_delta ALTER COLUMN tx SET DEFAULT pg_current_xact_id();   -- the transaction that wrote it
CREATE INDEX life_delta_tx ON life_delta (tx);

CREATE OR REPLACE FUNCTION life_count_keep() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO public.life_delta (kind, state, d, made, node) SELECT core_report.kind_name(n.kind), n.state, 1, 1, n.node FROM came n;
  ELSIF TG_OP = 'DELETE' THEN
    INSERT INTO public.life_delta (kind, state, d, node) SELECT core_report.kind_name(o.kind), o.state, -1, o.node FROM went o;
  ELSE
    INSERT INTO public.life_delta (kind, state, d, node)
      SELECT x.k, x.s, x.d, x.node FROM went o JOIN came n USING (node)
       CROSS JOIN LATERAL (VALUES (core_report.kind_name(o.kind), o.state, -1, o.node), (core_report.kind_name(n.kind), n.state, 1, n.node)) x(k, s, d, node)
       WHERE (o.kind, o.state) IS DISTINCT FROM (n.kind, n.state);
  END IF;
  RETURN NULL;
END$$;

CREATE OR REPLACE FUNCTION core_life_fill_more(ms numeric) RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t0 timestamptz := clock_timestamp(); c bigint := 0; i bigint; after uuid; next uuid;
BEGIN
  IF NOT public.core_fill_may() THEN RETURN 0; END IF;   -- core_fill_may says no: this call does nothing
  IF NOT public.core_now_filled() THEN RETURN 0; END IF;   -- it walks node_now: until record state is filled it would count too few
  IF NOT pg_try_advisory_xact_lock(hashtext('life_count_fill')) THEN RETURN 0; END IF;   -- only drains take it
  IF (SELECT s.value->'kinds' FROM public.core_setting s WHERE s.key = 'life_count_fill') IS DISTINCT FROM public.core_life_kinds() THEN
    DELETE FROM public.life_delta; DELETE FROM public.life_count; DELETE FROM public.life_day;
    DELETE FROM public.core_setting WHERE key IN ('life_count_filled', 'life_count_folded');
    INSERT INTO public.core_setting (key, value) VALUES ('life_count_fill', jsonb_build_object('after', NULL, 'kinds', public.core_life_kinds()))
      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  END IF;
  after := (SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill');
  WHILE NOT public.core_life_filled() LOOP
    -- one statement, one snapshot: the batch's records counted, and the writers' deltas of them that this snapshot sees deleted
    WITH b AS (SELECT w.node, w.kind, w.state FROM public.node_now w WHERE after IS NULL OR w.node > after ORDER BY w.node LIMIT 1000),
         top AS (SELECT count(*) AS n, CASE WHEN count(*) = 1000 THEN (array_agg(b.node ORDER BY b.node DESC))[1] END AS t FROM b),
         seen AS (DELETE FROM public.life_delta d USING top
                   WHERE d.node IS NOT NULL AND (after IS NULL OR d.node > after) AND (top.t IS NULL OR d.node <= top.t)),
         put AS (INSERT INTO public.life_delta (kind, state, d) SELECT core_report.kind_name(b.kind), b.state, count(*) FROM b GROUP BY 1, 2)
    SELECT top.n, top.t INTO i, next FROM top;
    c := c + i;
    IF next IS NULL THEN                                 -- the last batch: every record after the cursor is counted
      UPDATE public.core_setting SET value = value || jsonb_build_object('after', NULL) WHERE key = 'life_count_fill';
      INSERT INTO public.core_setting (key, value) VALUES ('life_count_filled', 'true') ON CONFLICT (key) DO NOTHING;
      EXIT;
    END IF;
    UPDATE public.core_setting SET value = value || jsonb_build_object('after', next) WHERE key = 'life_count_fill';
    after := next;
    EXIT WHEN extract(epoch FROM clock_timestamp() - t0) * 1000 >= ms;
  END LOOP;
  PERFORM public.core_life_fold();
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_life_fold() RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE m bigint; c bigint; done boolean := public.core_life_filled();
  upto uuid := (SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill');
BEGIN
  m := (SELECT max(id) FROM public.life_delta);
  IF m IS NULL THEN RETURN 0; END IF;
  WITH g AS (DELETE FROM public.life_delta x WHERE x.id <= m AND (done OR x.node IS NULL OR x.node <= upto)
             RETURNING x.kind, x.state, x.d, x.made, x.day),
       n AS (INSERT INTO public.life_count AS t (kind, state, n) SELECT g.kind, g.state, sum(g.d) FROM g GROUP BY 1, 2 ORDER BY 1, 2
             ON CONFLICT (kind, state) DO UPDATE SET n = t.n + EXCLUDED.n),
       y AS (INSERT INTO public.life_day AS t (kind, day, made) SELECT g.kind, g.day, sum(g.made) FROM g WHERE g.made <> 0 GROUP BY 1, 2 ORDER BY 1, 2
             ON CONFLICT (kind, day) DO UPDATE SET made = t.made + EXCLUDED.made)
  SELECT count(*) INTO c FROM g;
  DELETE FROM public.life_count t WHERE t.n = 0;
  DELETE FROM public.life_day t WHERE t.day < current_date - 40;
  IF done THEN
    INSERT INTO public.core_setting (key, value)    -- a delta below upto that the fold did not see was still open: its transaction is not below xmin
      VALUES ('life_count_folded', jsonb_build_object('upto', m, 'xmin', pg_snapshot_xmin(pg_current_snapshot())::text))
      ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value;
  END IF;
  RETURN c;
END$$;

CREATE OR REPLACE FUNCTION core_life_count_check() RETURNS bigint LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  WITH upto AS (SELECT public.core_life_filled() AS done,
                       coalesce((SELECT (s.value->>'after')::uuid FROM public.core_setting s WHERE s.key = 'life_count_fill'),
                                '00000000-0000-0000-0000-000000000000') AS u),
       kept AS (SELECT x.kind, x.state, sum(x.n) AS n FROM (SELECT c.kind, c.state, c.n FROM public.life_count c
                  UNION ALL SELECT d.kind, d.state, d.d FROM public.life_delta d, upto WHERE upto.done OR d.node IS NULL OR d.node <= upto.u) x
                 GROUP BY 1, 2 HAVING sum(x.n) <> 0),
       seen AS (SELECT core_report.kind_name(w.kind) AS kind, w.state, count(*) AS n FROM public.node_now w, upto
                 WHERE upto.done OR w.node <= upto.u GROUP BY 1, 2)
  SELECT count(*) FROM kept k FULL JOIN seen s ON s.kind = k.kind AND s.state = k.state WHERE k.n IS DISTINCT FROM s.n
$$;

CREATE OR REPLACE FUNCTION core_report.life_report() RETURNS TABLE (kind text, live bigint, ended bigint, made_7d bigint, exact boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT x.kind, sum(x.n) FILTER (WHERE x.state = 1)::bigint, sum(x.n) FILTER (WHERE x.state = 4)::bigint,
         sum(x.made)::bigint, public.core_life_exact()
    FROM (SELECT c.kind, c.state, c.n, 0 AS made FROM public.life_count c
          UNION ALL SELECT d.kind, d.state, d.d, CASE WHEN d.day > current_date - 7 THEN d.made ELSE 0 END FROM public.life_delta d
           WHERE d.id > coalesce((SELECT (s.value->>'upto')::bigint FROM public.core_setting s WHERE s.key = 'life_count_folded'), 0)
              OR d.tx >= (SELECT (s.value->>'xmin')::xid8 FROM public.core_setting s WHERE s.key = 'life_count_folded')
          UNION ALL SELECT y.kind, 0, 0, y.made FROM public.life_day y WHERE y.day > current_date - 7) x
   GROUP BY 1 ORDER BY 1
$$;

DROP FUNCTION core_life_counted_upto();
DROP FUNCTION core_life_fill_lock();
