-- core/sql/01-roles.sql · the three roles. Run by a superuser, or by a role that is not one and holds CREATEROLE, CREATEDB and
-- BYPASSRLS and owns the database (a managed server's administrator; PostgreSQL 16 or later; spikes/o3-managed-pg).
--   core_owner  owns every table and function. No login. The walls (08) do not apply to it: its functions are the only way round them.
--   core_app    the application. Login. Walls forced. May do only what the grants in these files say.
--   core_rec    writes the change record (07). No login; nobody can become it.
-- Proven by: A6 (the application role cannot break a rule), A7 (a no-login record role), A9b (owner-rights functions under walls).
-- A9b ran with a superuser as owner; here the owner is an ordinary role that bypasses row security, which is all it needs.
DO $$BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_owner') THEN CREATE ROLE core_owner NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_app')   THEN CREATE ROLE core_app LOGIN; END IF;   -- its password is set by install.sh, never here
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_rec')   THEN CREATE ROLE core_rec NOLOGIN BYPASSRLS; END IF;
END$$;
-- The installing role acts as the owner (every later file: SET ROLE core_owner) and as the application (core/bootstrap.sql: SET
-- LOCAL ROLE core_app). A superuser needs no grant for that. Any other role does: since PostgreSQL 16 creating a role gives ADMIN
-- on it, not SET or INHERIT. core_app must have been created by this same role (here or before the install), or this line refuses.
GRANT core_owner, core_app TO CURRENT_USER WITH SET TRUE, INHERIT FALSE;   -- SET only: every file SETs ROLE explicitly
SELECT format('ALTER DATABASE %I OWNER TO core_owner', current_database()) \gexec
-- as core_owner, the database's owner (so a member of pg_database_owner, which owns schema public since PostgreSQL 15): an installing
-- role that only may SET ROLE to core_owner (no INHERIT, step 13) is not the schema's owner itself
SET ROLE core_owner;
-- the installing role keeps CONNECT by name, granted by the new owner: it would otherwise rely on inheriting ownership, and a
-- managed server revokes CONNECT from PUBLIC (step 13; a grant made before the owner change folds into the owner's own rights)
SELECT format('GRANT CONNECT ON DATABASE %I TO %I', current_database(), session_user) \gexec
ALTER SCHEMA public OWNER TO core_owner;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- no function of the core is callable unless a later file grants it by name
ALTER DEFAULT PRIVILEGES FOR ROLE core_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO PUBLIC;
RESET ROLE;
