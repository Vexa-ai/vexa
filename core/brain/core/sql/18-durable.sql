-- core/sql/18-durable.sql · the durable-commit pin: a login cannot turn durable commits off for its own writes.
-- Postgres facts this rests on (checked on the stand, postgres:16, core/tests/12_durable.py):
--   * synchronous_commit is a user-settable (USERSET) parameter: any login may SET it, SET LOCAL it, set_config() it, pass it in
--     the connection (PGOPTIONS / options=-c ...), and ALTER ROLE <itself> SET it as its own default. GRANT/REVOKE SET ON PARAMETER
--     (PG 15+) cannot take that away: revoking from PUBLIC does not restrict a USERSET parameter.
--   * the value that counts is the one in force at COMMIT.
-- So the guard is a DEFERRED constraint trigger that runs at COMMIT for every transaction that wrote node, link or fact: after
-- anything the session did inside the transaction, and refuses the commit (SQLSTATE VX003) when synchronous_commit is weaker
-- than "on" AND that value was set by the session, the connection or a role/database default (pg_settings.source), not by the
-- server's own configuration. The server's configuration (superuser only) stays the operator's choice: a dev stand that runs
-- the whole server with synchronous_commit=off is not refused; a production server runs it "on".
-- STILL OPEN, by construction: a session may SET CONSTRAINTS ALL IMMEDIATE (constraint triggers are always deferrable by that
-- statement), so the check fires at the end of the write statement, then SET LOCAL synchronous_commit = off before COMMIT.
-- Postgres has no commit hook in SQL to close that. The operational rule covers it (deploy/README.md): only brain-api holds the
-- core_app login, and brain-api never sets synchronous_commit or SET CONSTRAINTS.
-- Shape: a statement-level trigger on node, link and fact marks the transaction once (a row in durable_mark, keyed by its xid);
-- the deferred trigger sits on durable_mark, not on the core tables, so no trigger event is ever pending on fact or link (erase,
-- 13-erase.sql, ALTERs those tables inside its transaction, which Postgres refuses while events are pending). The mark row is
-- deleted by the deferred trigger itself, so the table stays empty between transactions.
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
