-- The class of every table of the core, and how its rows end. tests/done_static.py refuses a CREATE TABLE in sql/ that has no row here.
--   class  truth  what people and packages state: kept for good
--          now    one row for each thing that holds now, replaced when it changes
--          work   what the machine does: kept for a time
--          made   derived from the others, and can be made again from them
--   ends   never | with its record | with its transaction | after a term | made again
-- The report reads it (operating/report.sql, the class part), and the end of an install and of every step: a table with no row here is refused
-- with all that came with it (core_table_class_must), so no table is ever in a brain that nobody gave an end to.
SET ROLE core_owner;

-- Its rows are constants: a step that adds a table replaces the whole function, so a step writes no row for it.
CREATE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'after a term'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'after a term'),
  ('core_erasing', 'work', 'with its transaction'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'after a term'),
  ('core_worker_id', 'now', 'never'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'after a term'),
  ('landed', 'made', 'made again'),
  ('landed_kind', 'made', 'made again'),
  ('landed_decl', 'made', 'made again'),
  ('landed_hold', 'made', 'made again'),
  ('landed_name', 'made', 'made again'),       -- the names a package's Setups listed, kept while its row in landed stays
  ('release_right', 'now', 'with its record'),   -- the change rights a release gave; a row goes with its link or with the release that no longer gives it
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('core_vouched', 'now', 'with its record'),
  ('node_head', 'made', 'made again'),
  ('head_fill_made', 'work', 'after a term'),
  ('cgrant', 'made', 'made again'),
  ('search_idx', 'made', 'made again'),
  ('core_search_fill', 'now', 'never'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_fill', 'now', 'never'),
  ('search_doc_due', 'work', 'with its transaction'),  -- written and taken by the transaction that changed the record
  ('search_pending', 'work', 'after a term'),
  ('search_drain_at', 'now', 'never'),
  ('sort_entry', 'made', 'made again'),
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'work', 'after a term'),
  ('tool_session', 'work', 'after a term'),
  ('meter', 'made', 'never'),
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'made', 'made again'),         -- an erase takes the row with the edit record it is made from
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('sort_key_fill', 'made', 'made again'),    -- the place of a fill; it holds no record
  ('node_now', 'now', 'with its record'),     -- an erase takes the row with the record
  ('node_hand', 'now', 'with its record'),    -- an erase takes the rows with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'made', 'made again'),               -- made from the automations and their runs
  ('run_stream', 'now', 'never'),                  -- the stream a brain was last restored on
  ('life_count', 'made', 'made again'),
  ('life_day', 'made', 'after a term'),
  ('life_delta', 'work', 'after a term'),       -- ends with the next drain; holds a record's id and nothing else of it
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'made', 'after a term'),          -- a day's piece goes once every reader is past it
  ('change_default', 'made', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('event_in', 'made', 'after a term'),        -- let go after events_keep_days
  ('queue_item', 'made', 'made again'),        -- made from the queue's facts
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('receipt_fill', 'now', 'never'),            -- the place of a fill; it holds no record
  ('sight_mark', 'made', 'made again'),        -- an erase makes a record's rows again from the facts it leaves
  ('right_end', 'made', 'made again'),         -- an erase makes a record's rows again from the facts it leaves
  ('clock_place', 'now', 'never'),             -- where the lapse clock stands; it holds no record
  ('rights_fill', 'now', 'never'),             -- the place of a fill; it holds no record
  ('rights_fill_half', 'made', 'made again'),  -- halves read from the facts that wait for their pair, taken once paired
  ('rights_check', 'now', 'never'),            -- the cursor of the compare; it holds no record
  ('link_log', 'made', 'made again'),          -- an erase takes the ends of what it erases; a row with neither goes
  ('link_log_rest', 'made', 'made again'),     -- the piece of link_log for rows no month's piece takes
  ('link_log_fill', 'now', 'never')            -- the place of a fill; it holds no record
  ) t(name, class, ends) $$;
REVOKE ALL ON FUNCTION core_table_class() FROM PUBLIC;

-- Tables of the core with no row above: 0 when well; the health report asks it. What a step left for the way back is not asked: steps/leftovers names it.
CREATE FUNCTION core_table_class_check() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM pg_class c
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND NOT c.relispartition
     AND c.relname::text NOT IN ('order_idx', 'order_fill', 'core_write_rule')
     AND NOT EXISTS (SELECT 1 FROM public.core_table_class() k WHERE k.name = c.relname::text) $$;

-- The last word of an install (create-database.sh) and of every step (shared/deploy/run/migrate), in the same transaction, as core_owner.
CREATE FUNCTION core_table_class_must() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_table_class_check() <> 0 THEN
    RAISE EXCEPTION 'a table has no row in core_table_class (operating/classes.sql): say what it holds and how its rows end' USING ERRCODE = '23514';
  END IF;
END$$;
REVOKE ALL ON FUNCTION core_table_class_check(), core_table_class_must() FROM PUBLIC;
