-- Who may connect, and who owns what.
--
--   core_owner   owns every table and function. No login. Row security does not apply to it: its functions are the only way round.
--   core_app     the application. Login. Row security is forced. May do only what the grants in these files say.
--   core_rec     writes the change record (records/writers.sql). No login; nobody can become it.
--   core_verify  runs one health report (operating/report.sql). Login, one connection, no access to anything else.
--
-- Run by a superuser, or by a role that is not one, holds CREATEROLE, CREATEDB and BYPASSRLS and owns the database (the
-- administrator of a managed server; PostgreSQL 16 or later). Passwords are set by the installer, never here.
DO $$BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_owner')  THEN CREATE ROLE core_owner NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_app')    THEN CREATE ROLE core_app LOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_rec')    THEN CREATE ROLE core_rec NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_verify') THEN CREATE ROLE core_verify LOGIN CONNECTION LIMIT 1; END IF;
END$$;

-- How long one transaction of the application may run. The change stream (reading/changes.sql) moves on only when every older transaction
-- has ended, so one left open delays every reader. PostgreSQL 16 bounds a statement and an idle gap; the API itself cancels a
-- transaction of many short statements (server.py, TX_MAX_S). These apply to new sessions.
ALTER ROLE core_app SET statement_timeout = '30s';
ALTER ROLE core_app SET idle_in_transaction_session_timeout = '5s';

-- The installing role acts as the owner (every later file: SET ROLE core_owner) and as the application (first-operator.sql: SET
-- LOCAL ROLE core_app). A superuser needs no grant for that. Any other role does: since PostgreSQL 16 creating a role gives ADMIN
-- on it, not SET or INHERIT. core_app must have been created by this same role (here or before the install), or this line refuses.
GRANT core_owner, core_app TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;   -- SET only: every file sets its role itself
SELECT format('ALTER DATABASE %I OWNER TO core_owner', current_database()) \gexec
-- as core_owner, the database's owner (so a member of pg_database_owner, which owns schema public since PostgreSQL 15): an installing
-- role that only may SET ROLE to core_owner (no INHERIT) is not the schema's owner itself
SET ROLE core_owner;
-- the installing role keeps CONNECT by name, granted by the new owner: it would otherwise rely on inheriting ownership, and a
-- managed server revokes CONNECT from PUBLIC (a grant made before the owner change would fold into the owner's own rights)
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), session_user) \gexec
ALTER SCHEMA public OWNER TO core_owner;

-- No function is callable by everyone: each file ends with the functions the application may call.
ALTER DEFAULT PRIVILEGES FOR ROLE core_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- The schema is reachable by name only, so core_verify reaches nothing in it.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO core_app, core_rec;
RESET ROLE;
