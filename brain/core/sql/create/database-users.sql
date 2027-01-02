-- Who may connect, and who owns what.
--
--   core_owner    owns every table and function. Nobody connects as this user. The walls do not hold it: its functions are the only way round them.
--   core_app      the API. The walls hold it, and it may do only what api-may-call.sql says.
--   core_facts    writes the Facts in the Brain's own name (brains-own-facts.sql). Nobody connects as this user, and nobody can become it.
--   core_reader   asks for the report on the Brain (health/report.sql), over one connection, and reaches nothing else.
--
-- Run by a superuser; or by a user who is none, owns the database, has CREATEROLE, CREATEDB, BYPASSRLS and REPLICATION, and ADMIN on those of the four that
-- exist already: the administrator of a managed server. Passwords are not given here.
-- `create` runs it first, and shared/deploy/run/start again at every start: a copy that was put up on another server knows none of this. So it may be run at any time.
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT * FROM (VALUES ('core_owner', 'NOLOGIN BYPASSRLS'), ('core_app', 'LOGIN'), ('core_facts', 'NOLOGIN BYPASSRLS'), ('core_reader', 'LOGIN CONNECTION LIMIT 1')) w(name, says)
            WHERE NOT EXISTS (SELECT 1 FROM pg_roles p WHERE p.rolname = w.name) LOOP
    BEGIN
      EXECUTE format('CREATE ROLE %I %s', r.name, r.says);
    EXCEPTION WHEN duplicate_object OR unique_violation THEN NULL;                   -- another Brain on this server made it at this very moment
    END;
  END LOOP;
  -- a superuser passes every wall, and only another superuser could take that away: so this stops and says it
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname IN ('core_owner', 'core_app', 'core_facts', 'core_reader') AND rolsuper) THEN
    RAISE EXCEPTION 'one of the four users of the database is a superuser' USING ERRCODE = '23514';
  END IF;
END $$;

-- Whatever they could do before, they can do what stands here and no more. Only what differs is written: two Brains made at once on one server would
-- otherwise write the same row, and one of them would fail.
SELECT format('ALTER ROLE %I %s', r.rolname, w.says) FROM pg_roles r JOIN (VALUES
    ('core_owner',  'NOLOGIN NOCREATEROLE NOCREATEDB BYPASSRLS',                                    false, true),
    ('core_facts',  'NOLOGIN NOCREATEROLE NOCREATEDB BYPASSRLS',                                    false, true),
    ('core_app',    'LOGIN NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION',                      true,  false),
    ('core_reader', 'LOGIN NOCREATEROLE NOCREATEDB NOBYPASSRLS NOREPLICATION CONNECTION LIMIT 1',   true,  false)
  ) w(name, says, connects, passes_walls) ON r.rolname = w.name
 WHERE (r.rolcanlogin, r.rolcreaterole, r.rolcreatedb, r.rolbypassrls) IS DISTINCT FROM (w.connects, false, false, w.passes_walls)
    OR (w.connects AND r.rolreplication) OR (w.name = 'core_reader' AND r.rolconnlimit <> 1)
\gexec

-- How long they may wait and work. Whoever waits long for a lock, or leaves a transaction open, holds up all who write, and the news of changes
-- (reading/changes.sql). Said for this database alone: the users are the whole server's, and another Brain on it has its own times.
SELECT format('ALTER ROLE %I IN DATABASE %I SET %s = %L', t.name, current_database(), t.what, t.long) FROM (VALUES
    ('core_app',    'statement_timeout',                   '30s'),    -- as long as a request to the API lives, as in core/api/request/time_limit.py#REQUEST_SECONDS. An install and an erase say their own
    ('core_app',    'lock_timeout',                        '5s'),     -- a write takes far less: whoever waits longer is told to ask again (55P03)
    ('core_app',    'idle_in_transaction_session_timeout', '5s'),     -- between two questions of one write the API only works something out: after this it is gone
    ('core_app',    'transaction_timeout',                 '300s'),   -- the end of all. An erase has less (LAST_SECONDS in core/api/erase), an install never more, as in core/sql/nodes/settings.sql#install_seconds.most
    ('core_app',    'tcp_keepalives_idle',                 '10s'),    -- these four as the API asks it of the database, core/api/server/wire.py: a copy whose machine is gone says no goodbye, and holds the lead
    ('core_app',    'tcp_keepalives_interval',             '5s'),     -- and its locks for as long as the database takes it to be there. So that is half a minute, and not the two hours of most servers
    ('core_app',    'tcp_keepalives_count',                '4'),
    ('core_app',    'tcp_user_timeout',                    '30s'),
    ('core_reader', 'statement_timeout',                   '120s'),   -- one part of the report, or a hundred thousand Nodes of it
    ('core_reader', 'lock_timeout',                        '1s')      -- who only looks holds up nobody who writes
  ) t(name, what, long)
 WHERE NOT EXISTS (SELECT 1 FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole JOIN pg_database d ON d.oid = s.setdatabase
                    WHERE r.rolname = t.name AND d.datname = current_database() AND t.what || '=' || t.long = ANY (s.setconfig))
\gexec

-- Whoever runs these files works as core_owner in them. A superuser may do so anyway; for others PostgreSQL wants it said. SET and not INHERIT: each file
-- says itself as whom it works.
SELECT 'GRANT core_owner TO CURRENT_USER WITH SET TRUE, INHERIT FALSE'
 WHERE NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user)
   AND (NOT pg_has_role(current_user, 'core_owner', 'SET') OR pg_has_role(current_user, 'core_owner', 'USAGE'))
\gexec

SELECT format('ALTER DATABASE %I OWNER TO core_owner', current_database()) \gexec
SET ROLE core_owner;
-- By name: whoever is not named does not connect. And by the new owner, because what the old one gave turns into the owner's own.
SELECT format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', current_database()) \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO %I, core_app, core_reader', current_database(), session_user) \gexec
ALTER SCHEMA public OWNER TO core_owner;

-- What is made from here on is open to nobody until a file says to whom.
ALTER DEFAULT PRIVILEGES FOR ROLE core_owner REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO core_app, core_facts, core_reader;
