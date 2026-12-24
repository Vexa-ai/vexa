-- Durable commits: a login cannot turn them off for its own writes.
-- synchronous_commit may be set by any login, for itself or for one transaction, and the value at COMMIT counts. So a deferred trigger
-- runs at COMMIT for every transaction that wrote node, link or fact, and refuses it (VX003) when the value is weaker than "on" and was
-- set by the session, the connection or a role or database default. The server's own configuration stays the administrator's choice.
-- Not closed: a session may SET CONSTRAINTS ALL IMMEDIATE and weaken the setting afterwards. Only the API holds the application's login,
-- and it does neither.
-- The deferred trigger sits on durable_mark, not on the core tables: erase alters those inside its transaction, which PostgreSQL
-- refuses while trigger events are pending on them.
SET ROLE core_owner;

CREATE TABLE durable_mark (tx xid8 PRIMARY KEY);   -- one row per writing transaction, while it runs; empty otherwise
CREATE FUNCTION core_durable_mark() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO public.durable_mark VALUES (pg_current_xact_id()) ON CONFLICT DO NOTHING;
  RETURN NULL;
END$$;
CREATE TRIGGER zz_durable_node AFTER INSERT OR UPDATE OR DELETE ON node FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_link AFTER INSERT OR UPDATE OR DELETE ON link FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();
CREATE TRIGGER zz_durable_fact AFTER INSERT ON fact FOR EACH STATEMENT EXECUTE FUNCTION core_durable_mark();

-- pg_settings (a view over every setting) is read only when the value is weaker than "on", to name where it came from.
CREATE FUNCTION core_durable_guard() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v text := current_setting('synchronous_commit'); src text;
BEGIN
  IF v NOT IN ('on', 'remote_apply') THEN
    SELECT setting, source INTO v, src FROM pg_settings WHERE name = 'synchronous_commit';
    IF v NOT IN ('on', 'remote_apply') AND src NOT IN ('default', 'configuration file', 'command line', 'environment variable') THEN
      RAISE EXCEPTION 'durable commits are required: synchronous_commit = % set by %', v, src USING ERRCODE = 'VX003';
    END IF;
  END IF;
  DELETE FROM public.durable_mark WHERE tx = NEW.tx;
  RETURN NULL;
END$$;
CREATE CONSTRAINT TRIGGER durable_guard AFTER INSERT ON durable_mark DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION core_durable_guard();
