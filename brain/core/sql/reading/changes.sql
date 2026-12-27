-- The change stream: the facts themselves, filtered by the caller's access when read. There is no events table.
--
-- The cursor is not a fact id: transactions commit out of id order, so "id > last seen" would lose a fact that a slow transaction commits
-- later. It is a window of transactions [lo, hi): hi is the snapshot's xmin, so every transaction below it has ended and the window is
-- complete. The next window starts where this one ends: nothing lost, nothing twice. Inside a window facts come in id order.
SET ROLE core_owner;

-- The top of a new window.
CREATE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric, now()     -- t is kept in the answer for the callers; unused
$$;

-- The facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first. The window is read
-- by its two keys, its distinct nodes are judged in one core_access call, and only the page that passes is read whole. A record of the
-- core needs change on its node, except a run of an automation, and a lapse, which its holder may read (core_lapse_seen).
CREATE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR hi IS NULL THEN RETURN; END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM public.fact f
       WHERE f.tx >= lo::text::xid8 AND f.tx < hi::text::xid8 AND f.id > coalesce(after, 0)
         AND (nodes IS NULL OR f.node = ANY (nodes))
         AND NOT public.core_stream_before(f.id, f.tx)),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- a holder's lapse half
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- ---- Which nodes changed
-- Each API process asks every 0.25 s and wakes the readers that wait on those nodes; a woken reader reads core_stream as its own caller.
-- Nothing on the write path: a notification would put every commit in one line. Answers node ids only, at most lim; `whole` means more
-- changed than that. It runs with no caller.
CREATE FUNCTION core_stream_changes(lo numeric, lim int) RETURNS TABLE (hi numeric, nodes uuid[], whole boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS MATERIALIZED (SELECT pg_snapshot_xmin(pg_current_snapshot()) AS x, greatest(least(coalesce(lim, 1000), 1000), 1) AS n),
       c AS (SELECT DISTINCT w.node FROM (SELECT f.node FROM public.fact f                   -- pin: OFFSET 0 keeps the range scan alone
                                           WHERE lo IS NOT NULL AND f.tx >= lo::text::xid8 AND f.tx < (SELECT m.x FROM m) OFFSET 0) w
              LIMIT (SELECT m.n + 1 FROM m))
  SELECT m.x::text::numeric, (SELECT array_agg(c.node) FROM c), (SELECT count(*) FROM c) > m.n FROM m
$$;

CREATE FUNCTION core_stream_top(lo numeric, lim int) RETURNS TABLE (h numeric, t timestamptz, more boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH m AS (SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric AS h),
       s AS (SELECT least(m.h, coalesce((SELECT f.tx::text::numeric + 1 FROM public.fact f
                                          WHERE f.tx >= lo::text::xid8 AND f.tx < m.h::text::xid8
                                          ORDER BY f.tx OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1), m.h)) AS h, m.h AS now_h FROM m)
  SELECT s.h, now(), s.h < s.now_h FROM s
$$;

-- ---- One transaction in pieces
-- A transaction can hold more facts than one statement reads in its bound. core_stream reads its whole window before it takes a page, so a
-- window that is one such transaction costs the whole transaction on every page. These two read one piece of one transaction, by the index
-- fact_tx (tx, id) alone: nothing of the transaction outside (after, upto] is read. Only a transaction that has ended for every reader is
-- cut (below the snapshot's xmin, as a window's top is): its facts no longer change, so the pieces miss nothing and repeat nothing.
-- core_stream_cut answers a fact id without the access filter: a caller learns how many facts a transaction holds, never their nodes, text
-- or writers, as core_stream_top tells which transactions hold facts. Filtering it would read the transaction's facts and judge their
-- nodes, which is the cost these two exist to avoid.

-- Where a piece of transaction lo ends: the id of the lim-th fact after `after`, or NULL when fewer are left. Reads the index only.
CREATE FUNCTION core_stream_cut(lo numeric, after bigint, lim int) RETURNS bigint
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL THEN RETURN NULL; END IF;
  IF lo < 0 OR lo >= pg_snapshot_xmin(pg_current_snapshot())::text::numeric THEN
    RAISE EXCEPTION 'transaction % has not ended for every reader', lo USING ERRCODE = '22023';
  END IF;
  RETURN (SELECT f.id FROM public.fact f WHERE f.tx = lo::text::xid8 AND f.id > coalesce(after, 0)
           ORDER BY f.id OFFSET greatest(least(coalesce(lim, 100), 1000), 1) - 1 LIMIT 1);
END$$;

-- core_stream on one piece of transaction lo: its facts with after < id <= upto, on the nodes given (or all), that the caller may see.
CREATE FUNCTION core_stream_part(lo numeric, after bigint, upto bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp SET jit = off SET plan_cache_mode = force_generic_plan AS $$
#variable_conflict use_column
DECLARE res text[];
BEGIN
  IF nullif(current_setting('core.caller', true), '') IS NULL OR lo IS NULL OR upto IS NULL THEN RETURN; END IF;
  IF lo < 0 OR lo >= pg_snapshot_xmin(pg_current_snapshot())::text::numeric THEN
    RAISE EXCEPTION 'transaction % has not ended for every reader', lo USING ERRCODE = '22023';
  END IF;
  res := ARRAY(SELECT r.source FROM public.core_reserved_source r);
  RETURN QUERY
    WITH w AS MATERIALIZED (
      SELECT f.id, f.node, public.core_fact_change_only(f.source, f.body, res) AS co,
             CASE WHEN f.source = 'core' AND f.body ? 'lapsed' THEN public.core_lapse_seen(f.node, f.body) ELSE false END AS ls
        FROM public.fact f
       WHERE f.tx = lo::text::xid8 AND f.id > coalesce(after, 0) AND f.id <= upto
         AND (nodes IS NULL OR f.node = ANY (nodes))
         AND NOT public.core_stream_before(f.id, f.tx)),
    v AS MATERIALIZED (SELECT a.id, a.chg FROM public.core_access(ARRAY(SELECT DISTINCT w.node FROM w)) a),
    k AS MATERIALIZED (
      SELECT w.id, w.node FROM w LEFT JOIN v ON v.id = w.node WHERE (v.id IS NOT NULL AND (v.chg OR NOT w.co)) OR w.ls   -- as core_stream
       ORDER BY w.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1))
    SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM k JOIN public.fact f ON f.node = k.node AND f.id = k.id
     ORDER BY f.id;
END$$;

-- ---- Who may call these
GRANT EXECUTE ON FUNCTION
  core_stream_mark(), core_stream(numeric, numeric, timestamptz, bigint, uuid[], int), core_stream_changes(numeric, int),
  core_stream_top(numeric, int), core_stream_cut(numeric, bigint, int), core_stream_part(numeric, bigint, bigint, uuid[], int)
 TO core_app;
