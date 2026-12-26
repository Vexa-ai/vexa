-- deploy/migrations/73.sql · step 72 -> 73 (core/sql/72-tally.sql, 14 Dec 2026): tally groups. core_tally also groups by a pair of
-- fields' values (byp2 beside byp): a group is the pair, ranked as before (greatest n, ties by the first value, then the second),
-- answered with value2 beside value. brain-api's group_by (1 or 2 fields the kind declares, at most 200 groups, else refused) and
-- count_where (one split condition) call it. The nodes are the same: core_find's own, read the same way, so a hidden node is not
-- counted, grouped or judged. With no byp2 the answer is step 70's, byte for byte.
-- The signature gains one argument, DEFAULT NULL. CREATE OR REPLACE cannot change a function's arguments, so the step drops the
-- step-70 core_tally and creates the new one in its one transaction; the grants are given again as they were (core_app). A call
-- of step-72 code (ten or fifteen arguments) resolves to the new function through the defaults and gets the step-70 answer.
-- NODATA: DROP FUNCTION and CREATE FUNCTION only; no table, column, index or trigger; nothing stored is written.
-- Undo: DROP FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int, text[]),
-- then deploy/migrations/70.sql's CREATE FUNCTION with its REVOKE and GRANT.
-- from_sql: 54e2473d7fd1b6af
-- compat_min: 56
SET ROLE core_owner;

DROP FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int);

CREATE FUNCTION core_tally(tk text, cond jsonb, tp text[], u text, hrs int, bef int, sp jsonb, step int, most_read int, most int,
                           ofp text[] DEFAULT NULL, agg text DEFAULT NULL, byp text[] DEFAULT NULL, most_groups int DEFAULT NULL,
                           most_cells int DEFAULT NULL, byp2 text[] DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp SET jit = off AS $$
#variable_conflict use_column
DECLARE me uuid := nullif(current_setting('core.caller', true), '')::uuid;
        np int := CASE WHEN jsonb_typeof(sp) = 'array' THEN jsonb_array_length(sp) ELSE 0 END;
        t0 timestamptz := now(); lo timestamp; hi timestamp; w jsonb := cond;
        ids uuid[] := '{}'; sqs bigint[] := '{}'; got uuid[]; gots bigint[]; m int; lastm bigint; sent bigint; below bigint; nxt bigint;
        judged bigint := 0; one int; cut boolean := false;
        fk text[]; res text[]; out jsonb; ncell bigint;
        vz jsonb := CASE agg WHEN 'count' THEN '0'::jsonb WHEN 'sum' THEN '"0"'::jsonb ELSE 'null'::jsonb END;   -- v of no node
        z0 jsonb; zv jsonb;
BEGIN
  IF me IS NULL OR coalesce(step, 0) < 1 OR coalesce(most_read, 0) < 1 OR coalesce(most, 0) < 1 OR np > 8
     OR (sp IS NOT NULL AND jsonb_typeof(sp) <> 'array')
     OR (u IS NULL) <> (tp IS NULL) OR (u IS NULL) <> (hrs IS NULL)
     OR (u IS NOT NULL AND (u NOT IN ('hour', 'day', 'week', 'month') OR coalesce(cardinality(tp), 0) NOT BETWEEN 1 AND 6
                            OR hrs < 1 OR coalesce(bef, 0) < 0 OR hrs + coalesce(bef, 0) > 8784))
     OR (ofp IS NULL) <> (agg IS NULL)
     OR (agg IS NOT NULL AND (agg NOT IN ('count', 'sum', 'least', 'most', 'latest') OR coalesce(cardinality(ofp), 0) NOT BETWEEN 1 AND 6))
     OR (byp IS NOT NULL AND (coalesce(cardinality(byp), 0) NOT BETWEEN 1 AND 6 OR coalesce(most_groups, 0) < 1 OR coalesce(most_cells, 0) < 1))
     OR (byp2 IS NOT NULL AND (byp IS NULL OR coalesce(cardinality(byp2), 0) NOT BETWEEN 1 AND 6))
     THEN RETURN NULL; END IF;
  IF u IS NOT NULL THEN
    hi := (t0 - make_interval(hours => coalesce(bef, 0))) AT TIME ZONE 'UTC'; lo := hi - make_interval(hours => hrs);
    IF (SELECT count(*) FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval)) > most THEN
      RAISE EXCEPTION 'tally: more than % buckets', most USING ERRCODE = '54000';
    END IF;
    w := jsonb_build_object('all', CASE WHEN cond IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(cond) END
           || jsonb_build_array(jsonb_build_object('path', 'record.' || array_to_string(tp, '.'), 'op', 'past_within', 'value', (hrs + coalesce(bef, 0)) * 3600)));
  END IF;
  -- the nodes: core_find, at most step entries a call and most_read in all (lim = scan, so every candidate of a call is judged); on from
  -- its sentinel, or from the last match when every candidate matched, until the index has no more or most_read are judged (then partial).
  -- Each node's seq with it (find's own order: latest with no tp)
  LOOP
    one := least(step, most_read - judged);
    SELECT coalesce(array_agg(f.id) FILTER (WHERE f.id IS NOT NULL), '{}'), coalesce(array_agg(f.seq) FILTER (WHERE f.id IS NOT NULL), '{}'),
           count(f.id)::int, (array_agg(f.seq ORDER BY f.seq) FILTER (WHERE f.id IS NOT NULL))[1], max(f.seq) FILTER (WHERE f.id IS NULL)
      INTO got, gots, m, lastm, sent
      FROM public.core_find(tk, NULL, w, NULL, NULL, NULL, false, below, false, one, one) f;
    ids := ids || got; sqs := sqs || gots; judged := judged + one;
    nxt := CASE WHEN sent IS NOT NULL THEN sent WHEN m >= one THEN lastm END;
    EXIT WHEN nxt IS NULL OR nxt IS NOT DISTINCT FROM below;
    IF judged >= most_read THEN cut := true; EXIT; END IF;
    below := nxt;
  END LOOP;
  SELECT array_agg(DISTINCT k) INTO fk FROM jsonb_array_elements(coalesce(sp, '[]'::jsonb)) p(c), unnest(public.core_where_fact_kinds(p.c)) k;
  IF cardinality(fk) > 0 THEN res := ARRAY(SELECT r.source FROM public.core_reserved_source r); END IF;
  z0 := (SELECT coalesce(jsonb_agg(0), '[]'::jsonb) FROM generate_series(1, np));
  zv := (SELECT coalesce(jsonb_agg(vz), '[]'::jsonb) FROM generate_series(1, np));
  -- the count, grouped here: each node once (core_access again, the right find judged it with), its time, each of sp, its group and value.
  -- A bucket's key is its time, or 'infinity' for the one bucket with no tp (answered at null), so every match below is an equality
  WITH q AS (SELECT z.zi, max(z.zs) AS sq FROM unnest(ids, sqs) z(zi, zs) GROUP BY z.zi),
  r AS (
    SELECT v.id, v.body, a.chg, q.sq,
           CASE WHEN left(ltrim(v.body), 1) = '{' AND pg_input_is_valid(v.body, 'jsonb') THEN v.body::jsonb ELSE public.b2_json(v.body) END AS j,
           CASE WHEN tp IS NOT NULL AND pg_input_is_valid(v.body, 'json') THEN public.core_epoch(v.body::json #> tp) END AS e
      FROM public.core_access(ARRAY(SELECT q.zi FROM q)) a JOIN public.node v ON v.id = a.id JOIN q ON q.zi = v.id),
  b AS (
    SELECT r.id, r.sq, r.e,
           CASE WHEN u IS NOT NULL THEN date_trunc(u, to_timestamp(r.e) AT TIME ZONE 'UTC') ELSE 'infinity'::timestamp END AS at,
           ARRAY(SELECT public.core_when_rec(public.core_rec_facts(r.j, r.id, fk, r.chg, res), r.body, sp -> g.i, t0)::int
                   FROM generate_series(0, np - 1) g(i) ORDER BY g.i) AS h,
           CASE WHEN byp IS NOT NULL THEN r.j #>> byp END AS gv, CASE WHEN byp2 IS NOT NULL THEN r.j #>> byp2 END AS gv2,
           CASE WHEN ofp IS NOT NULL THEN r.j #> ofp END AS x
      FROM r WHERE u IS NULL OR (r.e >= extract(epoch FROM lo AT TIME ZONE 'UTC') AND r.e <= extract(epoch FROM hi AT TIME ZONE 'UTC'))),
  -- each node's group size first (a window over b itself), then the groups ranked on it: greatest n first, ties by value, null last
  bk AS (SELECT b.*, count(*) OVER (PARTITION BY b.at, b.gv, b.gv2) AS gk_n FROM b),
  bx AS (
    SELECT bk.*, CASE WHEN agg NOT IN ('count', 'latest') THEN coalesce(jsonb_typeof(bk.x) = 'number', false)
                      ELSE coalesce(jsonb_typeof(bk.x) <> 'null', false) END AS ok,
           CASE WHEN jsonb_typeof(bk.x) = 'number' THEN bk.x::numeric END AS xn,
           CASE WHEN byp IS NOT NULL THEN dense_rank() OVER (PARTITION BY bk.at ORDER BY bk.gk_n DESC, bk.gv COLLATE "C" NULLS LAST,
                                                                 bk.gv2 COLLATE "C" NULLS LAST) END AS rk
      FROM bk),
  ex AS (
    SELECT bx.*, l.lvl, l.gk, l.gk2, l.grk, p.i
      FROM bx
      CROSS JOIN LATERAL (SELECT 'b'::text AS lvl, NULL::text AS gk, NULL::text AS gk2, NULL::bigint AS grk
                          UNION ALL SELECT CASE WHEN bx.rk <= most_groups THEN 'g' ELSE 'o' END, CASE WHEN bx.rk <= most_groups THEN bx.gv END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.gv2 END,
                                           CASE WHEN bx.rk <= most_groups THEN bx.rk END WHERE byp IS NOT NULL) l
      CROSS JOIN LATERAL (SELECT 0 AS i UNION ALL SELECT g.i FROM generate_series(1, np) g(i) WHERE bx.h[g.i] = 1) p),
  ag AS (
    SELECT ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i, count(*) AS n, max(ex.rk) AS mrk,
           CASE agg WHEN 'count' THEN to_jsonb(count(*) FILTER (WHERE ex.ok))
                    WHEN 'sum' THEN to_jsonb(coalesce(sum(ex.xn) FILTER (WHERE ex.ok), 0)::text)
                    WHEN 'most' THEN to_jsonb(max(ex.xn) FILTER (WHERE ex.ok)::text)
                    WHEN 'latest' THEN (array_agg(ex.x ORDER BY ex.e DESC NULLS LAST, CASE WHEN tp IS NULL THEN ex.sq END DESC NULLS LAST, ex.id DESC)
                                          FILTER (WHERE ex.ok))[1]
                    WHEN 'least' THEN to_jsonb(((array_agg(ex.xn ORDER BY ex.xn) FILTER (WHERE ex.ok))[1])::text) END AS v
      FROM ex GROUP BY ex.at, ex.lvl, ex.gk, ex.gk2, ex.grk, ex.i),
  rw AS (
    SELECT ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk, max(ag.n) FILTER (WHERE ag.i = 0) AS n, max(ag.mrk) AS mrk,
           (array_agg(ag.v) FILTER (WHERE ag.i = 0))[1] AS v,
           coalesce(jsonb_object_agg(ag.i::text, ag.n) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sn,
           coalesce(jsonb_object_agg(ag.i::text, coalesce(ag.v, 'null'::jsonb)) FILTER (WHERE ag.i > 0), '{}'::jsonb) AS sv
      FROM ag GROUP BY ag.at, ag.lvl, ag.gk, ag.gk2, ag.grk),
  ro AS (
    SELECT rw.at, rw.lvl, rw.gk, rw.gk2, rw.grk, rw.n, rw.mrk,
           jsonb_build_object('n', rw.n) || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(rw.v, vz)) END AS nv,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sn -> g.i::text, '0'::jsonb) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sa,
           (SELECT coalesce(jsonb_agg(coalesce(rw.sv -> g.i::text, vz) ORDER BY g.i), '[]'::jsonb) FROM generate_series(1, np) g(i)) AS sva
      FROM rw),
  -- a group's or other's split (and split_v) only with sp; a bucket's split always, as at step 68
  gs AS (
    SELECT ro.*, ro.nv || CASE WHEN np = 0 THEN '{}'::jsonb ELSE jsonb_build_object('split', ro.sa)
                            || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('split_v', ro.sva) END END AS o
      FROM ro WHERE ro.lvl <> 'b'),
  gj AS (SELECT gs.at, jsonb_agg(jsonb_build_object('value', gs.gk)
                                  || CASE WHEN byp2 IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('value2', gs.gk2) END || gs.o ORDER BY gs.grk) AS groups,
                count(*) AS k
           FROM gs WHERE gs.lvl = 'g' GROUP BY gs.at),
  oj AS (SELECT gs.at, jsonb_build_object('groups', gs.mrk - most_groups) || gs.o AS o FROM gs WHERE gs.lvl = 'o'),
  s AS (SELECT x.at FROM generate_series(date_trunc(u, lo), date_trunc(u, hi), ('1 ' || u)::interval) x(at) WHERE u IS NOT NULL
        UNION ALL SELECT 'infinity'::timestamp WHERE u IS NULL)
  SELECT jsonb_build_object('buckets', coalesce(jsonb_agg(
           jsonb_build_object('at', CASE WHEN u IS NOT NULL THEN to_char(s.at, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') END,
                              'n', coalesce(tb.n, 0), 'split', coalesce(tb.sa, z0))
           || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('v', coalesce(tb.nv -> 'v', vz), 'split_v', coalesce(tb.sva, zv)) END
           || CASE WHEN byp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('groups', coalesce(gj.groups, '[]'::jsonb)) END
           || CASE WHEN oj.o IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('other', oj.o) END ORDER BY s.at), '[]'::jsonb),
         'scanned', (SELECT count(*) FROM r), 'partial', cut)
         || CASE WHEN ofp IS NULL THEN '{}'::jsonb ELSE jsonb_build_object('skipped', (SELECT count(*) FROM bx WHERE NOT bx.ok)) END,
         sum(greatest(1, coalesce(gj.k, 0) + CASE WHEN oj.o IS NULL THEN 0 ELSE 1 END))
    INTO out, ncell
    FROM s LEFT JOIN ro tb ON tb.at = s.at AND tb.lvl = 'b' LEFT JOIN gj ON gj.at = s.at LEFT JOIN oj ON oj.at = s.at;
  IF byp IS NOT NULL AND ncell > most_cells THEN
    RAISE EXCEPTION 'tally: more than % cells', most_cells USING ERRCODE = '54000';
  END IF;
  RETURN out;
END$$;

REVOKE ALL ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int, text[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION core_tally(text, jsonb, text[], text, int, int, jsonb, int, int, int, text[], text, text[], int, int, text[]) TO core_app;
