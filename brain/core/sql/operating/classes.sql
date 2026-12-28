-- The class of every table of the core, and how its rows end. tests/done_static.py refuses a CREATE TABLE in sql/ that has no row here.
--   class  truth  what people and packages state: kept for good
--          now    one row for each thing that holds now, replaced when it changes
--          work   what the machine does: kept for a time
--          made   derived from the others, and can be made again from them
--   ends   never | with its record | with its run | with its transaction | after a term | made again
-- The report reads it (operating/report.sql, the class part), and the end of an install and of every step: a table with no row here is refused
-- with all that came with it (core_table_class_must), so no table is ever in a brain that nobody gave an end to.
SET ROLE core_owner;

-- The name of the schema these files make: the first line of steps/ledger names it too. Whoever asks what form a base has asks this,
-- never which tables it holds.
CREATE FUNCTION core_schema() RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$ SELECT 'whole-1' $$;
GRANT EXECUTE ON FUNCTION core_schema() TO core_app;

-- Its rows are constants: a step that adds a table replaces the whole function, so a step writes no row for it.
CREATE FUNCTION core_table_class() RETURNS TABLE (name text, class text, ends text) LANGUAGE sql IMMUTABLE
SET search_path = pg_catalog, pg_temp AS $$
  SELECT * FROM (VALUES
  ('node', 'truth', 'never'),
  ('link', 'truth', 'never'),
  ('link_member', 'truth', 'never'),
  ('link_grant', 'truth', 'never'),
  ('link_other', 'truth', 'never'),
  ('fact', 'truth', 'never'),                  -- but an outside event past its term
  ('core_reserved_source', 'now', 'never'),
  ('closure', 'made', 'made again'),
  ('core_creator', 'now', 'with its record'),
  ('core_setting', 'now', 'never'),
  ('node_end', 'made', 'made again'),
  ('core_carry', 'work', 'after a term'),
  ('core_operator_id', 'now', 'never'),
  ('core_pass', 'work', 'with its transaction'),
  ('core_declared_right', 'now', 'with its record'),
  ('core_declared_node', 'now', 'with its record'),
  ('core_sweeping', 'work', 'with its transaction'),
  ('core_erasing', 'work', 'with its transaction'),
  ('core_trimming', 'work', 'with its transaction'),
  ('lapse_sweep', 'work', 'after a term'),
  ('core_write_row', 'now', 'never'),
  ('core_write_decision', 'now', 'never'),
  ('durable_mark', 'work', 'with its transaction'),
  ('core_worker_id', 'made', 'made again'),
  ('run', 'work', 'after a term'),
  ('run_kept', 'work', 'with its run'),
  ('run_note', 'work', 'with its run'),
  -- the five landed tables: written by the install of a release, carried as they stand
  ('landed', 'now', 'with its record'),
  ('landed_kind', 'now', 'with its record'),
  ('landed_decl', 'now', 'with its record'),
  ('landed_hold', 'now', 'with its record'),
  ('landed_name', 'now', 'with its record'),
  ('release_right', 'now', 'with its record'),   -- the change rights a release gave; a row goes with its link or with the release that no longer gives it
  ('core_write_rule_yes', 'now', 'never'),
  ('core_place', 'now', 'with its record'),
  ('core_boxes', 'now', 'with its record'),
  ('setup_name', 'made', 'made again'),        -- what each Setup lists; goes with the Setup
  ('cgrant', 'made', 'made again'),
  ('search_doc', 'made', 'made again'),
  ('search_doc_due', 'work', 'with its transaction'),  -- written and taken by the transaction that changed the record
  ('sort_kind', 'made', 'made again'),
  ('queue_open', 'made', 'made again'),          -- the open items and their leases: made from the queue's ties; a lease ends with the switch
  ('queue_claimed', 'now', 'with its record'),   -- the queues somebody claimed from: only they have rows in queue_open
  ('tool_session', 'work', 'after a term'),
  ('meter', 'work', 'after a term'),           -- a day's counter goes after meters_keep_days; one with no day stays with its limit
  ('sight_due', 'work', 'with its record'),    -- the worker takes the row once the broker's sight it names is gone
  ('node_key', 'made', 'made again'),         -- an erase takes the row with the key record it is made from
  ('node_rev', 'truth', 'with its record'),    -- a record's earlier texts: made from nothing else, so carried; an erase takes them
  ('sort_key', 'made', 'made again'),         -- an erase takes a record's entries with the record
  ('node_now', 'made', 'made again'),        -- a record's head, made from the record; an erase takes the row with the record
  ('core_waits', 'work', 'with its transaction'),  -- the filing takes the row before its transaction ends
  ('consent_open', 'made', 'made again'),          -- an erase takes a person's rows with the person
  ('consent_used', 'work', 'after a term'),        -- uses older than eight days go
  ('run_due', 'now', 'with its record'),            -- the worker's own: the newest slot it queued; carried as it stands
  ('change_in', 'work', 'after a term'),       -- taken by the sequencer
  ('change', 'work', 'after a term'),          -- positions are data: carried with the facts; a day's piece goes after change_keep_days, once every reader is past it
  ('change_default', 'work', 'after a term'),  -- stays empty while the pieces are made ahead
  ('change_top', 'now', 'never'),              -- the last position given
  ('receipt', 'work', 'after a term'),         -- let go after answers_keep_days; an erase takes the answers of the record
  ('right_end', 'made', 'made again'),         -- an erase makes a record's rows again from the facts it leaves
  ('clock_place', 'now', 'never'),             -- where the lapse clock stands; it holds no record
  ('hand', 'made', 'made again'),        -- whose hand is on another's record; made from link and core_creator
  ('session_end', 'work', 'after a term'),     -- a sign-out or a revoke goes at the end of its session's own life
  ('own_delete', 'work', 'after a term'),      -- a start of a person's own delete goes two days after it closed
  ('used_once', 'work', 'after a term'),       -- a use goes when what was used would have expired by itself
  ('signin_code', 'work', 'after a term')      -- a sign-in code goes at its own end
  ) t(name, class, ends) $$;
REVOKE ALL ON FUNCTION core_table_class() FROM PUBLIC;

-- Tables of the core with no row above: 0 when well; the health report asks it.
CREATE FUNCTION core_table_class_check() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM pg_class c
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND NOT c.relispartition
     AND NOT EXISTS (SELECT 1 FROM public.core_table_class() k WHERE k.name = c.relname::text) $$;

-- The last word of an install (create-database.sh) and of every step (shared/deploy/run/migrate), in the same transaction, as core_owner.
CREATE FUNCTION core_table_class_must() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_table_class_check() <> 0 THEN
    RAISE EXCEPTION 'a table has no row in core_table_class (operating/classes.sql): say what it holds and how its rows end' USING ERRCODE = '23514';
  END IF;
END$$;
REVOKE ALL ON FUNCTION core_table_class_check(), core_table_class_must() FROM PUBLIC;
