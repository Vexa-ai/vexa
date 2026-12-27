-- find's candidates from the search table (reading/search-doc.sql) instead of search_idx, for a find with words.
-- The core setting find_reads_search_doc switches it; it ships off, and only the operator changes it (operating/settings.sql).
-- Off, or while the table's fill runs, find reads search_idx exactly as before. The candidates are the same either way: the records
-- under one of the caller's keys that hold every term, newest first; the filters after them (scope, sight, ends, the condition) are
-- the same code, so the answers are the same ids in the same order.
SET ROLE core_owner;

CREATE FUNCTION core_find_doc_on() RETURNS boolean LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT EXISTS (SELECT 1 FROM public.core_setting s WHERE s.key = 'find_reads_search_doc' AND s.value = 'true'::jsonb)
     AND EXISTS (SELECT 1 FROM public.search_doc_fill f WHERE f.done) $$;

-- The records under one of the keys ks that hold every term of ts, by seq past below, up or newest first; the caller takes as many as
-- it needs. The matches are read whole from the index and only then put in order. The function may use no plan but bitmaps (the
-- settings below), and its one condition an index serves is the GIN one on keys and words: so neither a scan of the whole table nor a
-- walk of it in seq order is a plan it can take, whatever the planner's numbers say. Its price is the caller's own matches.
CREATE FUNCTION core_find_doc(ks uuid[], ts text[], below bigint, up boolean)
RETURNS TABLE (seq bigint, node uuid) LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp SET jit = off
SET enable_seqscan = off SET enable_indexscan = off SET enable_indexonlyscan = off SET enable_tidscan = off AS $$
#variable_conflict use_column
DECLARE ws bigint[] := public.core_search_words(ts);
BEGIN
  RETURN QUERY
    WITH m AS MATERIALIZED (
      SELECT d.seq, d.node FROM public.search_doc d
       WHERE d.keys && ks AND d.words @> ws AND (below IS NULL OR CASE WHEN up THEN d.seq + 0 > below ELSE d.seq + 0 < below END))
    SELECT m.seq, m.node FROM m ORDER BY CASE WHEN up THEN m.seq ELSE -m.seq END;
END$$;
