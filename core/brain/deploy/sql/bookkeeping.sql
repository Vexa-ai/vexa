-- deploy/sql/bookkeeping.sql · migrate's own record, apart from the core. Schema brain_deploy, owned by the migrating role.
-- One row per schema step applied. The app role may read it (readyz), nothing else.
-- Created only when absent (step 18): after the first install the database is core_owner's, a non-superuser admin no longer holds
-- CREATE on it, and CREATE SCHEMA IF NOT EXISTS checks that right before it looks (found on PostgreSQL 17.12, 22 Nov).
DO $$ BEGIN
  IF to_regnamespace('brain_deploy') IS NULL THEN CREATE SCHEMA brain_deploy; END IF;
END $$;
CREATE TABLE IF NOT EXISTS brain_deploy.schema_version (
  seq        int PRIMARY KEY,
  sql_sha    text NOT NULL,
  build      text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT now()
);
-- compat_min: the lowest code step that still runs on this schema step (forward-only rule; /readyz reads it). NULL = seq.
ALTER TABLE brain_deploy.schema_version ADD COLUMN IF NOT EXISTS compat_min int;
