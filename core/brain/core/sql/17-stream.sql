-- core/sql/17-stream.sql · stream: events derived from the facts at read time (the change record and every appended fact),
-- filtered by the caller's access check when read. No events table. Built 20 Nov 2026, proven by core/api/stream_test.py.
--
-- Why the cursor is not a fact id: ids come from a sequence, and transactions commit out of id order, so "id > last seen"
-- loses a fact that a slow transaction commits later with a lower id. The cursor is a WINDOW OF TRANSACTIONS instead:
--   h   = the snapshot's xmin when the window was opened: every transaction below it has finished, so the window
--         [previous h, h) is complete and the next one starts where it ends (no loss, no repeat);
--   t   = the earliest start time of any transaction still running then (or now): every fact of a later window was written by
--         a transaction that started at or after t, and fact.at is its transaction's start (now()), so the scan of a window
--         reads facts with at >= t only (index fact_at).
-- Inside a window facts come in id order, `after` resuming a window that was larger than one page.
-- Row xids are 32-bit; they are widened against the current xid8 (exact for rows younger than 2^31 transactions; frozen rows,
-- xid 2, are older than any window).
SET ROLE core_owner;

CREATE INDEX fact_at ON fact (at);

CREATE FUNCTION core_xid_full(x xid, cur xid8) RETURNS numeric LANGUAGE sql IMMUTABLE AS $$
  SELECT cur::text::numeric - ((((cur::text::numeric % 4294967296) - x::text::numeric) + 4294967296) % 4294967296)
$$;

-- a new window's top: (h, t) now
CREATE FUNCTION core_stream_mark() RETURNS TABLE (h numeric, t timestamptz) LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT pg_snapshot_xmin(pg_current_snapshot())::text::numeric,
         least(now(), coalesce((SELECT min(a.xact_start) FROM pg_stat_activity a WHERE a.backend_xid IS NOT NULL OR a.backend_xmin IS NOT NULL), now()))
$$;

-- the facts of the window [lo, hi) with id > after, on the nodes given (or all), that the caller may see, oldest first
CREATE FUNCTION core_stream(lo numeric, hi numeric, t timestamptz, after bigint, nodes uuid[], lim int)
RETURNS TABLE (id bigint, node uuid, body jsonb, source text, by uuid, at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  WITH cur AS (SELECT pg_snapshot_xmax(pg_current_snapshot()) AS c)
  SELECT f.id, f.node, f.body, f.source, f.by, f.at FROM public.fact f, cur
   WHERE f.at >= t AND f.id > coalesce(after, 0)
     AND (nodes IS NULL OR f.node = ANY (nodes))
     AND public.core_xid_full(f.xmin, cur.c) >= lo AND public.core_xid_full(f.xmin, cur.c) < hi
     AND nullif(current_setting('core.caller', true), '') IS NOT NULL AND public.core_may_see(f.node)
   ORDER BY f.id LIMIT greatest(least(coalesce(lim, 100), 1000), 1)
$$;
GRANT EXECUTE ON FUNCTION core_stream_mark(), core_stream(numeric, numeric, timestamptz, bigint, uuid[], int) TO core_app;

-- core_stream_mark as written in this file reads other sessions' transaction start times, which needs pg_read_all_stats on
-- core_owner. 19-fact-tx.sql replaces it with one that reads no other session, so a fresh install grants nothing here (the
-- grant needed a superuser, or ADMIN on pg_read_all_stats, and 19 took it back: no net change).
