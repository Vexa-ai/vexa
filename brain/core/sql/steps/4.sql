-- deploy/migrations/4.sql · step 3 -> 4: the durable-commit pin (core/sql/18-durable.sql), nothing else. Additive: two functions, a mark table, three statement triggers and one deferred
-- constraint trigger on the mark table. Code of step 1 on runs unchanged on it (brain-api never sets synchronous_commit).
-- from_sql: 9eae2b597c3ef755
-- compat_min: 1
SET ROLE core_owner;

CREATE TABLE durable_mark (tx xid8 PRIMARY KEY);   -- one row per writing transaction, while it runs; empty otherwise

CREATE FUNCTION core_durable_mark() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.durable_mark VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;

CREATE FUNCTION core_durable_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text; src text;
BEGIN
  SELECT setting, source INTO v, src FROM pg_settings WHERE name = 'synchronous_commit';
  IF v NOT IN ('on', 'remote_apply') AND src NOT IN ('default', 'configuration file', 'command line', 'environment variable') THEN
    RAISE EXCEPTION 'durable commits are required: synchronous_commit = % set by %', v, src USING ERRCODE = 'VX003';
  END IF;
  DELETE FROM public.durable_mark WHERE tx = NEW.tx;
  RETURN NULL;
END$$;

CREATE TRIGGER zz_durable_node AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_link AFTER INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_fact AFTER INSERT ON fact FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE CONSTRAINT TRIGGER durable_guard AFTER INSERT ON durable_mark DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION core_durable_guard();
