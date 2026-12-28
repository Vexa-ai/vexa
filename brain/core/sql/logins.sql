-- Who may connect, and who owns what.
--
--   core_owner   owns every table and function. No login. Row security does not apply to it: its functions are the only way round.
--   core_app     the application. Login. Row security is forced. May do only what the grants in these files say.
--   core_rec     writes the change record (records/hand-over.sql). No login; nobody can become it.
--   core_verify  runs one health report (operating/report.sql). Login, one connection, no access to anything else.
--
-- Run by a superuser, or by a role that is not one, holds CREATEROLE, CREATEDB, BYPASSRLS and REPLICATION, has ADMIN on the core_ roles
-- that exist already and owns the database (the administrator of a managed server; PostgreSQL 16 or later). Passwords are set by the installer, never here.
DO $$BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_owner')  THEN CREATE ROLE core_owner NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_app')    THEN CREATE ROLE core_app LOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_rec')    THEN CREATE ROLE core_rec NOLOGIN BYPASSRLS; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_verify') THEN CREATE ROLE core_verify LOGIN CONNECTION LIMIT 1; END IF;
  -- a core role that is a superuser would pass every rule; only a superuser may take that away, so the install stops and says so
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname ~ '^core_(owner|rec|app|verify)$' AND rolsuper) THEN
    RAISE EXCEPTION 'stop core_role_above_the_rules' USING ERRCODE = '42501';
  END IF;
END$$;
-- whatever a role held before this install, it holds what its line says and no more. Only what differs is written, so two installs at
-- once on one server write nothing the other writes too («tuple concurrently updated»).
\if :{?app_connections} \else \set app_connections 20 \endif
\if :{?app_lock_wait}   \else \set app_lock_wait 5s \endif
\if :{?app_transaction} \else \set app_transaction 300s \endif
SELECT format('ALTER ROLE %I %s', r.rolname, w.says) FROM pg_roles r JOIN (VALUES
    ('core_owner',  'NOLOGIN NOCREATEROLE NOCREATEDB BYPASSRLS', false, true, -1),
    ('core_rec',    'NOLOGIN NOCREATEROLE NOCREATEDB BYPASSRLS', false, true, -1),
    ('core_app',    'LOGIN NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION CONNECTION LIMIT ' || (:'app_connections')::int, true, false,
                    (:'app_connections')::int),
    ('core_verify', 'LOGIN NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION CONNECTION LIMIT 1', true, false, 1)
  ) w(name, says, login, bypass, conns) ON r.rolname = w.name
 WHERE (r.rolcanlogin, r.rolcreaterole, r.rolcreatedb, r.rolbypassrls) IS DISTINCT FROM (w.login, false, false, w.bypass)
    OR (w.login AND (r.rolreplication OR r.rolconnlimit <> w.conns))
-- the timeouts are the login's in this database alone: a login is the whole server's, and another brain on it keeps its own
UNION ALL SELECT format('ALTER ROLE %I IN DATABASE %I SET %s = %L', x.r, current_database(), x.k, x.v) FROM (VALUES
    ('core_verify', 'statement_timeout', '120s'),   -- the report bounds itself; this bounds the report
    ('core_verify', 'lock_timeout', '1s'),
    ('core_app', 'statement_timeout', '30s'),
    ('core_app', 'idle_in_transaction_session_timeout', '5s'),
    ('core_app', 'lock_timeout', :'app_lock_wait'),
    ('core_app', 'transaction_timeout', CASE WHEN current_setting('server_version_num')::int >= 170000 THEN :'app_transaction' END)
  ) x(r, k, v)
 WHERE x.v IS NOT NULL AND NOT EXISTS (SELECT 1 FROM pg_db_role_setting s JOIN pg_roles o ON o.oid = s.setrole
                                        WHERE o.rolname = x.r AND s.setdatabase IN (0, (SELECT oid FROM pg_database WHERE datname = current_database())) AND x.k || '=' || x.v = ANY (s.setconfig)) \gexec

-- What the application's login may hold of the server, given at creation (create-database.sh passes them) and sane without them. The
-- server's connections are shared with whatever else runs on it; a lock waited for too long, or a transaction left open, holds every
-- other writer and the change stream (reading/stream.sql), which moves on only when every older transaction has ended.
--   app_connections   connections core_app may hold at once; 20
--   app_lock_wait     how long a statement waits for a lock; 5s
--   app_transaction   how long one transaction may run, idle or not; 300s (PostgreSQL 17 on; the API cancels one itself before, TX_MAX_S)

-- The installing role acts as the owner (every later file: SET ROLE core_owner) and as the application (first-operator.sql: SET
-- LOCAL ROLE core_app). A superuser needs no grant for that. Any other role does: since PostgreSQL 16 creating a role gives ADMIN
-- on it, not SET or INHERIT. core_app must have been created by this same role (here or before the install), or this line refuses.
-- SET only: each file sets its role itself
SELECT format('GRANT %I TO CURRENT_USER WITH SET TRUE, INHERIT FALSE', r) FROM unnest(ARRAY['core_owner', 'core_app']) r
 WHERE NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
   AND (NOT pg_has_role(current_user, r, 'SET') OR pg_has_role(current_user, r, 'USAGE')) \gexec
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
