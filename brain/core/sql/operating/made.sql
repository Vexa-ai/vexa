-- The register of made tables: every table whose rows are made from the truth (node, link, fact) and can be made again from it.
-- Each made table has two functions, named after it (a table whose name begins with core_ keeps that prefix once):
--   core_<table>_rebuild()  empties the table and makes it again from the truth; run only with the door shut (the carry)
--   core_<table>_check()    how many rows differ from what the truth makes; 0 when well
-- The carry (sql/carry) rebuilds every table here in this order and then asks every check. The health report does not: each check makes
-- its whole table again to compare, so it costs the whole base.
-- A table is listed after every made table its rebuild reads.
SET ROLE core_owner;

CREATE FUNCTION core_made() RETURNS TABLE (place int, name text) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT row_number() OVER ()::int, t.name FROM (VALUES
    ('node_end'),        -- ended records, from their end facts
    ('closure'),         -- membership and nesting at any depth, from the links
    ('node_key'),        -- the key a record was made at
    ('core_worker_id'),  -- the worker's identity, from the operator's key core:worker
    ('node_now'),        -- a record's head: kind, size, time, day of use
    ('right_end'),       -- rights that end, and those of "all" that ran out (condition 2)
    ('hand'),            -- whose hand is on another's record, for the sweep
    ('cgrant'),          -- grants that sit on a collection
    ('consent_open'),    -- open consents to join
    ('setup_name'),      -- what each Setup lists
    ('search_doc'),      -- one row a record: what a search reads
    ('sort_kind'),       -- the fields each kind's Type lists
    ('sort_key'),        -- a record's place in each order, under each key
    ('queue_open')       -- the open items of each queue, from the filings and their results
  ) t(name) $$;

-- The name of a made table's function: core_<table>_rebuild or core_<table>_check, qualified.
CREATE FUNCTION core_made_fn(t text, what text) RETURNS text LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  SELECT format('public.%I', 'core_' || regexp_replace(t, '^core_', '') || '_' || what) $$;

-- Made tables of the register whose rebuild or check is missing, or whose rebuild does not tell the rows it wrote: 0 when well.
CREATE FUNCTION core_made_check() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM public.core_made() m
   WHERE to_regclass('public.' || m.name) IS NULL
      OR (SELECT p.prorettype FROM pg_proc p WHERE p.oid = to_regprocedure(public.core_made_fn(m.name, 'rebuild') || '()'))
         IS DISTINCT FROM 'bigint'::regtype
      OR to_regprocedure(public.core_made_fn(m.name, 'check') || '()') IS NULL $$;

-- Makes every made table again, in the register's order. Refused while anybody else is connected to this database.
CREATE FUNCTION core_made_rebuild() RETURNS TABLE (name text, made bigint, seconds int) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
#variable_conflict use_column
DECLARE m record; t timestamptz; got text;
BEGIN
  -- a session of any login on this database (the owner is no superuser: another role's backend_type reads NULL, its user does not)
  IF EXISTS (SELECT 1 FROM pg_stat_activity a WHERE a.datname = current_database() AND a.pid <> pg_backend_pid() AND a.usesysid IS NOT NULL) THEN
    RAISE EXCEPTION 'the made tables are made again only with the door shut: another session is connected' USING ERRCODE = '55006';
  END IF;
  IF public.core_made_check() <> 0 THEN
    RAISE EXCEPTION 'a made table of the register has no rebuild or no check (core_made_check)' USING ERRCODE = '42883';
  END IF;
  FOR m IN SELECT * FROM public.core_made() ORDER BY place LOOP
    t := clock_timestamp();
    EXECUTE format('SELECT %s()::text', public.core_made_fn(m.name, 'rebuild')) INTO got;   -- a rebuild tells the rows it wrote
    EXECUTE format('ANALYZE public.%I', m.name);           -- a carried base plans with the statistics of what it now holds
    name := m.name; seconds := extract(epoch FROM clock_timestamp() - t)::int;
    made := got::bigint;
    RETURN NEXT;
  END LOOP;
END$$;

-- Each made table and how many of its rows differ from the truth, in the register's order.
CREATE FUNCTION core_made_differences() RETURNS TABLE (name text, differences bigint) LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE m record;
BEGIN
  FOR m IN SELECT * FROM public.core_made() ORDER BY place LOOP
    name := m.name;
    EXECUTE format('SELECT %s()', public.core_made_fn(m.name, 'check')) INTO differences;
    RETURN NEXT;
  END LOOP;
END$$;

-- Rows of a made or current table that name a record which is not there. 0 when well. Only tables with a column
-- `node` of type uuid are asked; each is read once.
CREATE FUNCTION core_orphans_check() RETURNS bigint LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE t text; n bigint; total bigint := 0;
BEGIN
  FOR t IN SELECT k.name FROM public.core_table_class() k
             JOIN pg_attribute a ON a.attrelid = to_regclass('public.' || k.name) AND a.attname = 'node' AND a.atttypid = 'uuid'::regtype
            WHERE k.class IN ('made', 'now') ORDER BY 1 LOOP
    EXECUTE format('SELECT count(*) FROM public.%I x WHERE NOT EXISTS (SELECT 1 FROM public.node n WHERE n.id = x.node)', t) INTO n;
    total := total + n;
  END LOOP;
  RETURN total;
END$$;

REVOKE ALL ON FUNCTION core_made(), core_made_fn(text, text), core_made_check(), core_made_rebuild(), core_made_differences(), core_orphans_check() FROM PUBLIC;
