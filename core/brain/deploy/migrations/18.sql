-- deploy/migrations/18.sql · step 17 -> 18 (core/sql/28-verify.sql): schema step 18: a narrow login for brain-verify, and migrate
-- runs again as a non-superuser admin (deploy/sql/bookkeeping.sql). The check functions stay the owner's;
-- core_verify may run exactly one SECURITY DEFINER report and nothing else: no table, no other function (no USAGE on schema
-- public), one connection. Its password is set by the deployer like core_app's (a SCRAM verifier, never in a statement).
-- from_sql: 322b2ea01e6c4974
-- compat_min: 17
SET ROLE core_owner;

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'core_verify') THEN
    RESET ROLE; CREATE ROLE core_verify LOGIN CONNECTION LIMIT 1; SET ROLE core_owner;
  END IF;
END $$;
-- core_verify reaches nothing in public: PUBLIC's default USAGE on the schema is taken back, and the core's own roles get it by name
REVOKE USAGE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO core_app, core_rec;

CREATE SCHEMA core_report;
REVOKE ALL ON SCHEMA core_report FROM PUBLIC;
CREATE FUNCTION core_report.verify_report() RETURNS TABLE (name text, faults bigint) LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE f text; n bigint;
BEGIN
  FOR f IN SELECT p.proname FROM pg_proc p JOIN pg_namespace s ON s.oid = p.pronamespace
            WHERE s.nspname = 'public' AND p.proname ~ '^core_[a-z_]*check$' AND p.pronargs = 0 ORDER BY 1 LOOP
    EXECUTE format('SELECT public.%I()', f) INTO n;
    name := f; faults := n; RETURN NEXT;
  END LOOP;
  -- the database's own setting (ALTER DATABASE ... SET synchronous_commit = on, step 13): 0 faults when on
  name := 'synchronous_commit'; faults := CASE WHEN EXISTS (SELECT 1 FROM pg_db_role_setting d JOIN pg_database b ON b.oid = d.setdatabase
             WHERE b.datname = current_database() AND d.setrole = 0 AND 'synchronous_commit=on' = ANY (d.setconfig)) THEN 0 ELSE 1 END;
  RETURN NEXT;
END$$;
REVOKE EXECUTE ON FUNCTION core_report.verify_report() FROM PUBLIC;
GRANT USAGE ON SCHEMA core_report TO core_verify;
GRANT EXECUTE ON FUNCTION core_report.verify_report() TO core_verify;
DO $$ BEGIN EXECUTE format('GRANT CONNECT ON DATABASE %I TO core_verify', current_database()); END $$;
