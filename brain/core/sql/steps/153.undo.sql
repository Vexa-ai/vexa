-- The undo of step 137, by hand only: migrate does not read it. It takes out what the step made, and nothing else: the facts are not
-- touched. When: the program of step 136 has to run on this database for longer than a day, so that change_in does not grow while nobody
-- numbers it. Run it as the migrating role, then delete step 137's line so migrate sees the database at step 136:
--   psql "$ADMIN_DSN" -v ON_ERROR_STOP=1 -1 -f core/sql/steps/153.undo.sql
--   psql "$ADMIN_DSN" -c "DELETE FROM brain_deploy.schema_version WHERE seq = 137"
-- from_step: 137 · to_sql: 47d09869a5e2685b (step 136's core/sql)
SET ROLE core_owner;

DROP TRIGGER change_in_fact ON fact;
DROP TRIGGER change_gone ON fact;
DROP FUNCTION change_in_fact(), change_gone(), core_change_seq(int), core_change_mark(), core_change_piece(date), core_change_held(),
  core_change_fill_more(int), core_change_fill_stop(), core_change_fill(), core_change_past(bigint), core_change_upkeep(int), core_change_compare(int),
  core_change_rebuilt(xid8, xid8), core_change_diff(xid8, xid8, bigint, bigint), core_change_check(), core_change_repair(xid8, xid8, bigint, bigint);
DROP TABLE change, change_in, change_top;
DROP SEQUENCE change_pos;
DELETE FROM core_setting WHERE key IN ('change_fill', 'change_compare', 'change_keep_days');
