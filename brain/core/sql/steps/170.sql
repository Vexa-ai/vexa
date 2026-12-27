-- What         a table with no class is refused by the database itself
-- Rows         none: two functions are added, no table is made and no row is written
-- Access       nobody sees or changes more or less: neither function is open to the application
-- Way back     the program of step 169 runs on this database: it calls neither function
-- from_sql: 72e0e6d7f5b6bdf3
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_table_class_check() RETURNS bigint LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
  SELECT count(*) FROM pg_class c
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND NOT c.relispartition
     AND c.relname::text NOT IN ('order_idx', 'order_fill', 'core_write_rule')
     AND NOT EXISTS (SELECT 1 FROM public.core_table_class() k WHERE k.name = c.relname::text) $$;

CREATE OR REPLACE FUNCTION core_table_class_must() RETURNS void LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  IF public.core_table_class_check() <> 0 THEN
    RAISE EXCEPTION 'a table has no row in core_table_class (operating/classes.sql): say what it holds and how its rows end' USING ERRCODE = '23514';
  END IF;
END$$;
REVOKE ALL ON FUNCTION core_table_class_check(), core_table_class_must() FROM PUBLIC;
