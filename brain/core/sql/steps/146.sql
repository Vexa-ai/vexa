-- What         one_setup is on unless a value is set
-- Rows         none: no table is made, and no row is written, changed or deleted
-- Access       nobody sees more or less: a release of a package in force keeps its Setup, as step 145 describes; a value set in
--              core_setting still wins over this default, both ways
-- Way back     146.undo.sql, or the program of step 145 on this database: the next release makes a Setup of its own again
-- from_sql: 55912834e69b7dff
-- compat_min: 56
SET ROLE core_owner;

CREATE OR REPLACE FUNCTION core_setting_defaults() RETURNS TABLE (key text, fallback jsonb) LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp AS $$
  VALUES
    ('worker_on', 'true'::jsonb),
    ('broker_identity', 'null'::jsonb),
    ('own_hosts', '[]'::jsonb),
    ('operator_email', 'null'::jsonb),
    ('runs_keep_days', 'null'::jsonb),
    ('write_rules_enforce', '[]'::jsonb),
    ('one_setup', 'true'::jsonb) $$;
