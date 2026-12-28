-- Reading the change stream (reading/stream.sql). A place is the last position read: a page costs the rows of the page and never the
-- history behind it, and an open transaction holds back only its own facts.
--
-- What a caller sees is decided once per page: the page's positions are read by their key, at most lim of them, its facts are read through
-- them, and their distinct nodes are judged in one core_access call. A record of the core needs change on its node, except a run of an
-- automation, and a lapse, which its holder may read (core_lapse_seen).
SET ROLE core_owner;

-- The facts at the next lim positions after `after`, up to hi when given, on the nodes given (or all), that the caller may see, in position
-- order. The last row has no fact: its upto is the last position read, where the reader stands next (NULL when none was there), its pos
-- how many positions were read (fewer than lim: nothing is left up to hi), and its body {"dropped": true} when positions after `after`
-- went with their pieces past the term before this reader came to them.
CREATE FUNCTION core_change_read(after bigint, hi bigint, nodes uuid[], lim int)
RETURNS TABLE (pos bigint, id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz, upto bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[]; n int := greatest(least(coalesce(lim, 100), 1000), 1);
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR after IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH p AS MATERIALIZED (
      SELECT c.pos, c.id, c.node FROM public.change c WHERE nodes IS NULL AND c.pos > after AND (hi IS NULL OR c.pos <= hi) ORDER BY c.pos LIMIT n),
    pn AS MATERIALIZED (
      SELECT x.pos, x.id, x.node FROM unnest(nodes) u(node)
        CROSS JOIN LATERAL (SELECT c.pos, c.id, c.node FROM public.change c WHERE c.node = u.node AND c.pos > after AND (hi IS NULL OR c.pos <= hi)
                             ORDER BY c.pos LIMIT n) x
       ORDER BY x.pos LIMIT n),
    pa AS MATERIALIZED (SELECT * FROM p UNION ALL SELECT * FROM pn),
    w AS MATERIALIZED (
      SELECT pa.pos, f.id, f.node, f.body, f.source, f.by, f.at, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM pa JOIN public.fact f ON f.node = pa.node AND f.id = pa.id),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS (SELECT w.*, coalesce(v.chg, false) AS chg FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls)
    -- an edit carries its earlier body to whoever may change the record, as the page gives it (core_edit_body)
    SELECT * FROM (SELECT k.pos, k.id, k.node, public.core_edit_body(k.node, k.source, k.body, k.chg), k.source, k.by, k.at, NULL::bigint
                     FROM k ORDER BY k.pos) e
    UNION ALL SELECT (SELECT count(*) FROM pa), NULL, NULL,
                     CASE WHEN after < coalesce((SELECT c.pos FROM public.change c ORDER BY c.pos LIMIT 1), public.core_change_mark() + 1) - 1
                          THEN '{"dropped": true}'::jsonb END,
                     NULL, NULL, NULL, (SELECT max(pa.pos) FROM pa);
END$$;

-- The top of a window from after with at most lim positions in it, and whether it stopped before the newest position.
CREATE FUNCTION core_change_top(after bigint, lim int, OUT hi bigint, OUT more boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT public.core_change_mark() AS top),
       q AS (SELECT (SELECT c.pos FROM public.change c WHERE c.pos > after ORDER BY c.pos
                      OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1) AS p)
  SELECT coalesce(least(q.p, m.top), greatest(m.top, after)), q.p IS NOT NULL AND q.p < m.top FROM m, q $$;

-- Which nodes changed after the position `after`, for the waking of waiting readers: at most lim nodes from at most 4 lim positions; whole
-- means more nodes changed than that. At rest it reads change_top's one row by its key and nothing else. Ids of records nobody judged, so
-- only the worker asks: each process's listener session acts as the worker.
CREATE FUNCTION core_change_nodes(after bigint, lim int) RETURNS TABLE (hi bigint, nodes uuid[], whole boolean)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET enable_seqscan = off AS $$
DECLARE top bigint := public.core_change_mark(); n int := greatest(least(coalesce(lim, 1000), 1000), 1);
BEGIN
  IF after IS NULL OR after >= top THEN                -- nothing new: the mark alone, which any session may read, and nothing more is asked
    RETURN QUERY SELECT greatest(top, coalesce(after, top)), NULL::uuid[], false; RETURN;
  END IF;
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads this' USING ERRCODE = '42501'; END IF;
  RETURN QUERY
    WITH r AS MATERIALIZED (SELECT c.pos, c.node FROM public.change c WHERE c.pos > after AND c.pos <= top ORDER BY c.pos LIMIT n * 4),
         d AS (SELECT DISTINCT r.node FROM r LIMIT n + 1)
    SELECT CASE WHEN (SELECT count(*) FROM r) = n * 4 THEN (SELECT max(r.pos) FROM r) ELSE top END,
           (SELECT array_agg(d.node) FROM d), (SELECT count(*) FROM d) > n;
END$$;

-- For the worker, over the positions (after, upto] of one window: whether something a group's package brought was changed, and which of
-- scopes something happened in.
CREATE FUNCTION core_groups_touched(after bigint, upto bigint, scopes uuid[], OUT changed boolean, OUT touched uuid[])
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET plan_cache_mode = force_custom_plan AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads this' USING ERRCODE = '42501'; END IF;
  WITH w AS MATERIALIZED (SELECT f.node, bool_or(f.source = 'core' AND f.body->>'op' LIKE 'node.%') AS moved
                            FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.id
                           WHERE c.pos > after AND c.pos <= upto GROUP BY f.node)
  SELECT EXISTS (SELECT 1 FROM w WHERE w.moved AND (EXISTS (SELECT 1 FROM public.core_place p WHERE p.id = w.node)
                                                    OR EXISTS (SELECT 1 FROM public.core_creator c JOIN public.core_place p ON p.keeper = c.holder WHERE c.node = w.node))),
         ARRAY(SELECT c.anc FROM w JOIN public.closure c ON c.node = w.node AND c.kind = 5 WHERE c.anc = ANY (scopes) UNION SELECT w.node FROM w WHERE w.node = ANY (scopes))
    INTO changed, touched;
END$$;

-- Whether the positions (after, upto] could have moved anyone's list of tools (packages/tools.sql). A record is a tool, a Setup or a
-- collection by its kind in node_now, as the list itself reads it: made, edited (before or after), ended, filed or granted. The worker
-- asks, for the window its listener just saw, which is at most 4,000 positions.
CREATE FUNCTION core_tools_moved(after bigint, upto bigint) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off AS $$
BEGIN
  IF public.core_caller() IS DISTINCT FROM public.core_worker() THEN RAISE EXCEPTION 'the worker reads this' USING ERRCODE = '42501'; END IF;
  RETURN (
  WITH f AS MATERIALIZED (
    SELECT f.node, f.body->>'op' AS op, f.body->>'kind' AS k, f.body->>'side' AS side,
           CASE WHEN f.body->>'op' = 'node.edit' THEN public.b2_json(public.core_text_before(f.node, f.body))->>'kind' END AS was
      FROM public.change c JOIN public.fact f ON f.node = c.node AND f.id = c.id
     WHERE after IS NOT NULL AND upto IS NOT NULL AND c.pos > after AND c.pos <= upto AND f.source = 'core'),
  held AS MATERIALIZED (   -- what was filed or granted and has something in it
    SELECT DISTINCT f.node FROM f
     WHERE ((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst'))
       AND EXISTS (SELECT 1 FROM public.closure c WHERE c.anc = f.node AND c.kind = 5))
  SELECT EXISTS (
    SELECT 1 FROM f LEFT JOIN public.node_now h ON h.node = f.node
     WHERE f.k IN ('1', '110')
        OR (f.op = 'node.edit' AND (h.kind IN ('Tool', 'Setup', 'Collection') OR f.was IN ('Tool', 'Setup', 'Collection')))
        OR (f.op IN ('node.end', 'node.unend') AND h.kind IN ('Tool', 'Setup', 'Collection'))
        OR (((f.k = '5' AND f.side = 'src') OR (f.k IN ('2', '3') AND f.side = 'dst')) AND h.kind IN ('Tool', 'Setup')))
    OR EXISTS (   -- a Tool or a Setup inside what was filed or granted: down from those collections only, never over every tool
          SELECT 1 FROM held JOIN public.closure c ON c.anc = held.node AND c.kind = 5
                             JOIN public.node_now t ON t.node = c.node AND t.kind IN ('Tool', 'Setup')));
END$$;

-- ---- Who may call these. Nobody may read the tables.
GRANT EXECUTE ON FUNCTION core_change_read(bigint, bigint, uuid[], int), core_change_top(bigint, int), core_change_nodes(bigint, int),
  core_groups_touched(bigint, bigint, uuid[]), core_tools_moved(bigint, bigint) TO core_app;
