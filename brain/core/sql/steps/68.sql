-- deploy/migrations/68.sql · step 67 -> 68 (core/sql/72-tally.sql, 12 Dec 2026): tally, a count of the nodes find answers, grouped by
-- a time bucket (hour, day, week from Monday, month from its 1st; UTC) in the database, with up to 8 conditions (split) counted each on
-- its own. One new function, core_tally(kind, cond, path, bucket, hours, before, split, step, most_read, most), which reads its nodes
-- with core_find itself (the same keys, candidates, core_access, ended and where), so a node find would hide is not counted, ever.
-- NODATA: CREATE FUNCTION only; no table, column, index or trigger; nothing stored is written. Code of step 56 on runs on it unchanged
-- (older code does not call it; GET /v1/tally answers only on code that ships with this step).
-- Undo: DROP FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int).
-- from_sql: d49ea5218a876662
-- compat_min: 56
SET ROLE core_owner;

CREATE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; got uuid[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint; judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784)) THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), count(f.id)::int,
           (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  -- the count, grouped here: each node once (core_access again, the right find judged it with), its time, each of sp
  WITH r AS (
    SELECT v.id, v.body, a.chg,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM public.core_access(ARRAY(SELECT DISTINCT x FROM unnest(ids) x)) a JOIN public.node v ON v.id = a.id),
  b AS (
    SELECT CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') END AS at,
           ARRAY(SELECT public.core_when_rec(public.core_rec_facts(r.j, r.id, fk, r.chg, res), r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT NULL::timestamp WHERE u IS NULL),
  c AS (SELECT b.at, count(*) AS k FROM b GROUP BY b.at),
  cp AS (SELECT b.at, g.i, sum(b.h[g.i]) AS k FROM b, generate_series(1, np) g(i) GROUP BY b.at, g.i)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(jsonb_build_object(
           'at', CASE WHEN s.at IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
           'n', coalesce(c.k, 0),
           'split', (SELECT coalesce(jsonb_agg(coalesce(cp.k, 0) ORDER BY g.i), '[]'::jsonb)
                       FROM generate_series(1, np) g(i) LEFT JOIN cp ON cp.at IS NOT DISTINCT FROM s.at AND cp.i = g.i)) ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
    INTO out FROM s LEFT JOIN c ON c.at IS NOT DISTINCT FROM s.at;
  RETURN out;
END$$;

REVOKE ALL ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int) TO core_app;
