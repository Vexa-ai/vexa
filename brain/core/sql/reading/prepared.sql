-- Prepared tables: what makes reading fast. None of them is the truth, and each can be made again from records, links and facts.
--
-- A write changes them in the same transaction. All answer the same questions, so one report and one repair serve them all:
--   core_<table>_rebuilt()   what the table should hold, made from the truth alone
--   core_<table>_diff()      the rows that differ, and how
--   core_<table>_check()     how many: 0 when well; the health report asks every one of them
--   core_<table>_repair()    puts the differing rows right and says how many it changed
-- A new prepared table is added to core_prepared() below and to the two functions after it.
SET ROLE core_owner;

-- complete: false while rows are still being made for what was written before the table; a reader then takes the slower way.
CREATE FUNCTION core_prepared() RETURNS TABLE (name text, says text, complete boolean) LANGUAGE sql STABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT 'closure'::text AS name, 'who is in which group, and what is filed in what, at any depth'::text AS says, true AS complete
  UNION ALL SELECT 'node_end', 'which records are ended', true
  UNION ALL SELECT 'node_head', 'one short line for each record: its kind, size and time', public.core_heads_filled()
  UNION ALL SELECT 'cgrant', 'which collections a holder has a right to', true
  UNION ALL SELECT 'search_idx', 'which records hold a word', EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done)
  UNION ALL SELECT 'sort_key', 'the records under each key in the order of their last write and of the fields a kind is sorted and bounded by', NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE NOT f.done) AND EXISTS (SELECT 1 FROM public.sort_key_fill f WHERE f.done)
  UNION ALL SELECT 'queue_open', 'the work that is not finished', true
$$;
REVOKE ALL ON FUNCTION core_prepared() FROM PUBLIC;

-- The list as the program before core_prepared() read it; it goes with the step that clears old tables.
CREATE VIEW prepared AS
  SELECT 'closure'::text AS name, 'who is in which group, and what is filed in what, at any depth'::text AS says, true AS complete
  UNION ALL SELECT 'node_end', 'which records are ended', true
  UNION ALL SELECT 'node_head', 'one short line for each record: its kind, size and time', public.core_heads_filled()
  UNION ALL SELECT 'cgrant', 'which collections a holder has a right to', true
  UNION ALL SELECT 'search_idx', 'which records hold a word', EXISTS (SELECT 1 FROM public.core_search_fill f WHERE f.done)
  UNION ALL SELECT 'sort_entry', 'the fields a kind is sorted and bounded by', NOT EXISTS (SELECT 1 FROM public.sort_kind f WHERE NOT f.done)
  UNION ALL SELECT 'queue_open', 'the work that is not finished', true;
REVOKE ALL ON prepared FROM PUBLIC;

-- How many rows of one prepared table differ from the truth.
CREATE FUNCTION prepared_difference(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RETURN CASE prepared_difference.name
    WHEN 'closure' THEN public.core_closure_check()
    WHEN 'node_end' THEN public.core_node_end_check()
    WHEN 'node_head' THEN public.core_node_head_check()
    WHEN 'cgrant' THEN public.core_cgrant_check()
    WHEN 'search_idx' THEN public.core_search_check()
    WHEN 'sort_key' THEN public.core_order_idx_check()
    WHEN 'queue_open' THEN public.core_queue_open_check()
  END;
END$$;

-- Makes one prepared table again and keeps the rows that were right. Returns how many it changed.
CREATE FUNCTION prepared_repair(name text) RETURNS bigint LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM public.core_prepared() p WHERE p.name = prepared_repair.name) THEN
    RAISE EXCEPTION 'no prepared table %', prepared_repair.name USING ERRCODE = '22023';
  END IF;
  RETURN CASE prepared_repair.name
    WHEN 'closure' THEN public.core_closure_repair()
    WHEN 'node_end' THEN public.core_node_end_repair()
    WHEN 'node_head' THEN public.core_node_head_repair()
    WHEN 'cgrant' THEN public.core_cgrant_repair()
    WHEN 'search_idx' THEN public.core_search_repair()
    WHEN 'sort_key' THEN public.core_order_idx_repair()
    WHEN 'queue_open' THEN public.core_queue_open_repair()
  END;
END$$;
