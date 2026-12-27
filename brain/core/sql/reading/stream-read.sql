-- Reading the change stream by position (reading/stream.sql): a reader's place is the last position it read, so a page costs the rows of the
-- page and never the history behind it, an open transaction holds back only its own facts, and a copy restored onto another server goes on
-- where it stood.
--
-- Both ways stand. Each reader asks core_change_on() before it reads; while it says false every reader reads the old stream
-- (reading/changes.sql) exactly as before. It says true only when the database's owner has set change_read to true in core_setting (the
-- API's login may only read that table), the fill has ended, and the comparison with the old stream has been clean for a day. When the
-- comparison finds a fault, it says false again at once, and the readers go back to the old stream by themselves.
--
-- A reader moving from one way to the other translates its place:
--   core_change_from(lo): from "every transaction below lo is read" to a position, and a floor up to a position: until it passes that
--     position the reader drops rows of transactions below the floor. Nothing is lost and nothing is read twice. Past it no such row is
--     left, and the floor goes: on a copy restored onto another server, whose new transactions may number below it, it would drop news.
--   core_change_back(after, floor): from "every position up to after is read" to the lowest transaction not read in full, only when no row
--     already read lies at or above it; otherwise NULL, and the reader stays on positions and asks again. Nothing is lost or read twice.
--   core_change_lo(after, floor): the same transaction whether or not a row read lies above it. It is what a kept place also says, for a
--     program that reads only the old stream: that one may read a row again, and starts no run twice for it (a run's id is made from its
--     automation and the fact id, work/runs.sql).
--
-- The filter of what a caller sees is core_stream's, word for word: the rows here are only ids, and the facts are read through them.
SET ROLE core_owner;

CREATE INDEX change_by_tx ON change (tx);   -- the translation of a place, both ways

-- ---- The switch
CREATE FUNCTION core_change_on() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT s.value = 'true'::jsonb FROM public.core_setting s WHERE s.key = 'change_read'), false)
     AND coalesce((SELECT (s.value->>'done')::boolean FROM public.core_setting s WHERE s.key = 'change_fill'), false)
     AND coalesce((SELECT (s.value->>'faults')::bigint = 0 AND (s.value->>'clean_since')::timestamptz <= now() - interval '1 day'
                     FROM public.core_setting s WHERE s.key = 'change_compare'), false) $$;

-- ---- Places, both ways
-- (after, floor, upto): read the rows with pos > after, leaving out those with tx < floor up to upto. Every row of a transaction from lo on lies
-- above after, every row below lo at or below upto. NULLs while a committed row below lo waits to be numbered: the reader asks again.
CREATE FUNCTION core_change_from(lo numeric, OUT after bigint, OUT floor numeric, OUT upto bigint) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  SELECT coalesce((SELECT min(c.pos) - 1 FROM public.change c WHERE c.tx >= lo::text::xid8), public.core_change_mark()), lo, public.core_change_mark()
   WHERE NOT EXISTS (SELECT 1 FROM public.change_in i WHERE i.tx < lo::text::xid8)
  UNION ALL SELECT NULL, NULL, NULL WHERE EXISTS (SELECT 1 FROM public.change_in i WHERE i.tx < lo::text::xid8) $$;

-- The lowest transaction that has a row not read by a reader at after: in change above it, not numbered yet, or not committed yet.
-- Rows below floor were read before the reader came to positions, so they do not count. Every transaction from floor on ended or is open:
-- the snapshot's xmin is never below floor. It reads at most the next 5,000 positions; a reader with more behind it gets the lowest
-- transaction the stream holds, one look by change_by_tx: lower than needed, so nothing is lost, and core_change_back says NULL for it.
CREATE FUNCTION core_change_lo(after bigint, floor numeric) RETURNS numeric LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH b AS MATERIALIZED (SELECT c.tx FROM public.change c WHERE c.pos > after ORDER BY c.pos LIMIT 5001)
  SELECT least(pg_snapshot_xmin(pg_current_snapshot()),
               (SELECT min(i.tx) FROM public.change_in i WHERE floor IS NULL OR i.tx >= floor::text::xid8),
               (SELECT min(b.tx) FROM b WHERE floor IS NULL OR b.tx >= floor::text::xid8),
               CASE WHEN (SELECT count(*) FROM b) > 5000 THEN (SELECT c.tx FROM public.change c ORDER BY c.tx LIMIT 1) END)::text::numeric $$;

-- core_change_lo, when the old stream read from it would give no row that was read already; else NULL. The look goes by change_by_tx over
-- the transactions from that one on, the rows since the oldest open transaction, never over the table.
CREATE FUNCTION core_change_back(after bigint, floor numeric) RETURNS numeric LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT l.lo FROM (SELECT public.core_change_lo(after, floor) AS lo) l
   WHERE NOT EXISTS (SELECT 1 FROM public.change c WHERE c.tx >= l.lo::text::xid8 AND c.pos <= after) $$;

-- ---- Readers
-- The facts at the next lim positions after `after`, up to hi when given (of transactions from floor on, when given), on the nodes given (or
-- all), that the caller may see, in position order. The positions are read by their key and their nodes judged in one core_access call, so a
-- page costs its own rows, each fact read once. The last row has no fact: its upto is the last position read, where the reader stands next (NULL when none was
-- there), and its pos how many positions were read: fewer than lim, and nothing is left up to hi.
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

-- The top of a window from after with at most lim rows below it, and whether it stopped before the newest position.
CREATE FUNCTION core_change_top(after bigint, lim int, OUT hi bigint, OUT more boolean) LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT public.core_change_mark() AS top),
       q AS (SELECT (SELECT c.pos FROM public.change c WHERE c.pos > after ORDER BY c.pos
                      OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1) AS p)
  SELECT coalesce(least(q.p, m.top), greatest(m.top, after)), q.p IS NOT NULL AND q.p < m.top FROM m, q $$;

-- Which nodes changed after the position `after`, for the change listener, as core_stream_changes answers by transaction. At rest, when
-- nothing was numbered after it, it reads change_top's one row by its key and nothing else.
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

-- core_groups_touched (work/worker.sql) over the positions (after, upto] in place of a window of transactions.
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

-- core_tools_moved (packages/tools.sql) over the positions (after, upto]: the same question, the window read from change.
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

-- ---- Who may call these: what core_app may call of the old stream, by position. Nobody may read the tables.
GRANT EXECUTE ON FUNCTION core_change_on(), core_change_mark(), core_change_from(numeric), core_change_lo(bigint, numeric), core_change_back(bigint, numeric),
  core_change_read(bigint, bigint, numeric, uuid[], int),
  core_change_top(bigint, int), core_change_nodes(bigint, int), core_groups_touched_at(bigint, bigint, numeric, uuid[]),
  core_tools_moved_at(bigint, bigint) TO core_app;
