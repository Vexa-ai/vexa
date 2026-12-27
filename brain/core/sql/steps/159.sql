-- What         the readers of the change stream may read it by position: a page costs its own rows, never the history behind it. One
--              setting, change_read in core_setting, which only the database's owner may write, decides; unset, every reader reads the
--              old stream as before. Functions that read by position, translate a reader's place both ways, and an index on the
--              transaction of each row of the stream, for the translation
-- Rows         none: no row of node, link, fact or of the stream is written, changed or deleted; the index is built on change
-- Access       nobody sees more or less: core_change_read filters with core_stream's own words; the stream's tables keep no policy and
--              no grant; core_app may call the new functions
-- Way back     the program before runs on this database as it is: nothing it reads changed. 155.undo.sql takes the step out whole
-- from_sql: 456ef70a118cf7af
-- compat_min: 56
-- locks_shared: change
SET ROLE core_owner;

CREATE INDEX change_by_tx ON change (tx);   -- the translation of a place, both ways

CREATE FUNCTION core_change_on() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value = 'true'::jsonb FROM public.core_setting s WHERE s.key = 'change_read'), false)
     AND coalesce((SELECT (s.value->>'done')::boolean FROM public.core_setting s WHERE s.key = 'change_fill'), false)
     AND coalesce((SELECT (s.value->>'faults')::bigint = 0 AND (s.value->>'clean_since')::timestamptz <= now() - interval '1 day'
                     FROM public.core_setting s WHERE s.key = 'change_compare'), false) $$;

CREATE FUNCTION core_change_from(lo numeric, OUT after bigint, OUT floor numeric, OUT upto bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT min(c.pos) - 1 FROM public.change c WHERE c.tx >= lo::text::xid8), public.core_change_mark()), lo, public.core_change_mark()
   WHERE NOT EXISTS (SELECT 1 FROM public.change_in i WHERE i.tx < lo::text::xid8)
  UNION ALL SELECT NULL, NULL, NULL WHERE EXISTS (SELECT 1 FROM public.change_in i WHERE i.tx < lo::text::xid8) $$;

CREATE FUNCTION core_change_lo(after bigint, floor numeric) RETURNS numeric LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH b AS MATERIALIZED (SELECT c.tx FROM public.change c WHERE c.pos > after ORDER BY c.pos LIMIT 5001)
  SELECT least(pg_snapshot_xmin(pg_current_snapshot()),
               (SELECT min(i.tx) FROM public.change_in i WHERE floor IS NULL OR i.tx >= floor::text::xid8),
               (SELECT min(b.tx) FROM b WHERE floor IS NULL OR b.tx >= floor::text::xid8),
               CASE WHEN (SELECT count(*) FROM b) > 5000 THEN (SELECT c.tx FROM public.change c ORDER BY c.tx LIMIT 1) END)::text::numeric $$;

CREATE FUNCTION core_change_back(after bigint, floor numeric) RETURNS numeric LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.lo FROM (SELECT public.core_change_lo(after, floor) AS lo) l
   WHERE NOT EXISTS (SELECT 1 FROM public.change c WHERE c.tx >= l.lo::text::xid8 AND c.pos <= after) $$;

CREATE FUNCTION core_change_read(after bigint, hi bigint, floor numeric, nodes uuid[], lim int)
RETURNS TABLE (pos bigint, id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz, upto bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[]; n int := greatest(least(coalesce(lim, 100), 1000), 1);
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR after IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (
      SELECT c.pos, c.id, c.node, c.tx FROM public.change c WHERE nodes IS NULL AND c.pos > after AND (hi IS NULL OR c.pos <= hi) ORDER BY c.pos LIMIT n),
    pn AS MATERIALIZED (
      SELECT x.pos, x.id, x.node, x.tx FROM unnest(nodes) u(node)
        CROSS JOIN LATERAL (SELECT c.pos, c.id, c.node, c.tx FROM public.change c WHERE c.node = u.node AND c.pos > after AND (hi IS NULL OR c.pos <= hi)
                                     ORDER BY c.pos LIMIT n) x
       ORDER BY x.pos LIMIT n),
    pa AS MATERIALIZED (SELECT * FROM p UNION ALL SELECT * FROM pn),
    w AS MATERIALIZED (
      SELECT pa.pos, f.id, f.node, f.body, f.source, f.by, f.at, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM pa JOIN public.fact f ON f.node = pa.node AND f.id = pa.id
       WHERE (floor IS NULL OR pa.tx >= floor::text::xid8) AND NOT public.core_stream_before(f.id, f.tx)),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS (SELECT w.* FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls)
    SELECT * FROM (SELECT k.pos, k.id, k.node, k.body, k.source, k.by, k.at, NULL::bigint FROM k ORDER BY k.pos) e
    UNION ALL SELECT (SELECT count(*) FROM pa), NULL, NULL, NULL, NULL, NULL, NULL, (SELECT max(pa.pos) FROM pa);
END$$;

CREATE FUNCTION core_change_top(after bigint, lim int, OUT hi bigint, OUT more boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT public.core_change_mark() AS top),
       q AS (SELECT (SELECT c.pos FROM public.change c WHERE c.pos > after ORDER BY c.pos
                      OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1) AS p)
  SELECT coalesce(least(q.p, m.top), greatest(m.top, after)), q.p IS NOT NULL AND q.p < m.top FROM m, q $$;

CREATE FUNCTION core_change_nodes(after bigint, lim int) RETURNS TABLE (hi bigint, nodes uuid[], whole boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
DECLARE
  top bigint := coalesce((SELECT t.pos FROM public.change_top t WHERE t.one), 0);   -- by its key: its row, not every page it has had
  n int := greatest(least(coalesce(lim, 1000), 1000), 1);
BEGIN
  IF after IS NULL OR after >= top THEN
    RETURN QUERY SELECT greatest(top, coalesce(after, top)), NULL::uuid[], false; RETURN;
  END IF;
  RETURN QUERY
    WITH r AS MATERIALIZED (SELECT c.pos, c.node FROM public.change c WHERE c.pos > after AND c.pos <= top ORDER BY c.pos LIMIT n * 4),
         d AS (SELECT DISTINCT r.node FROM r LIMIT n + 1)
    SELECT CASE WHEN (SELECT count(*) FROM r) = n * 4 THEN (SELECT max(r.pos) FROM r) ELSE top END,
           (SELECT array_agg(d.node) FROM d), (SELECT count(*) FROM d) > n;
END$$;

CREATE FUNCTION core_groups_touched_at(after bigint, upto bigint, floor numeric, scopes uuid[], OUT changed boolean, OUT touched uuid[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads this' USING ERRCODE = '42501'; END IF;
  WITH w AS MATERIALIZED (SELECT f.node, bool_or(f.source = 'core' AND f.body->>'op' LIKE 'node.%') AS moved
                            FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.id
                           WHERE c.pos > after AND c.pos <= upto AND (floor IS NULL OR c.tx >= floor::text::xid8) GROUP BY f.node)
  SELECT EXISTS (SELECT 1 FROM w WHERE w.moved AND (EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = w.node)
                                                    OR EXISTS (SELECT 1 FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE c.node = w.node))),
         ARRAY(SELECT c.anc FROM w JOIN public.closure c ON c.node = w.node AND c.kind = 5 WHERE c.anc = ANY (scopes) UNION SELECT w.node FROM w WHERE w.node = ANY (scopes))
    INTO changed, touched;
END$$;

CREATE FUNCTION core_tools_moved_at(after bigint, upto bigint) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN f.body->>'prev' END AS prev
      FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.id
     WHERE after IS NOT NULL AND upto IS NOT NULL AND c.pos > after AND c.pos <= upto AND f.source = 'core'),
  h AS MATERIALIZED (
    SELECT DISTINCT f.node FROM f
     WHERE ((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
       AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = f.node AND c.kind = 5))
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node n ON n.id = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit'
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'
                 OR f.prev LIKE '%"Tool"%' OR f.prev LIKE '%"Setup"%' OR f.prev LIKE '%"Collection"%'))
        OR (f.op IN ('node.end', 'node.unend')
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%' OR n.body LIKE '%"Collection"%'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
            AND (n.body LIKE '%"Tool"%' OR n.body LIKE '%"Setup"%')))
    OR (EXISTS (SELECT 1 FROM h) AND EXISTS (
          SELECT h.node FROM h
          INTERSECT
          SELECT up.anc FROM (SELECT t.id FROM public.node t WHERE t.body LIKE '%"Tool"%'
                              UNION ALL SELECT t.id FROM public.node t WHERE t.body LIKE '%"Setup"%') t,
                 LATERAL (SELECT c.anc FROM public.closure c WHERE c.node = t.id AND c.kind = 5 OFFSET 0) up))
$$;

GRANT EXECUTE ON FUNCTION core_change_on(), core_change_mark(), core_change_from(numeric), core_change_lo(bigint, numeric), core_change_back(bigint, numeric),
  core_change_read(bigint, bigint, numeric, uuid[], int),
  core_change_top(bigint, int), core_change_nodes(bigint, int), core_groups_touched_at(bigint, bigint, numeric, uuid[]),
  core_tools_moved_at(bigint, bigint) TO core_app;
