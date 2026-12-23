-- deploy/migrations/5.sql · step 4 -> 5: a comment in core/sql/03-tables.sql only (the open question on the first admin
-- replaced by its answer, 20 Nov 2026). No change to the database: the first admin is created by core/bootstrap.sql on a fresh
-- install only, never by a step. Code of step 1 on runs unchanged on it.
-- from_sql: 547a9787f7c91a3c
-- compat_min: 1
SELECT 1;
