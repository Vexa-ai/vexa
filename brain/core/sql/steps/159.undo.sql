-- The undo of step 155, by hand only: migrate does not read it. It takes out what the step made, and nothing else. Run it as the
-- migrating role, then delete step 155's line so migrate sees the database at step 154:
--   psql "$ADMIN_DSN" -v ON_ERROR_STOP=1 -1 -f core/sql/steps/159.undo.sql
--   psql "$ADMIN_DSN" -c "DELETE FROM brain_deploy.schema_version WHERE seq = 152"
-- from_step: 155 · to_sql: 64c17630e3ac3baa (step 157's core/sql)
SET ROLE core_owner;

DROP FUNCTION core_change_on(), core_change_from(numeric), core_change_lo(bigint, numeric), core_change_back(bigint, numeric),
  core_change_read(bigint, bigint, numeric, uuid[], int),
  core_change_top(bigint, int), core_change_nodes(bigint, int), core_groups_touched_at(bigint, bigint, numeric, uuid[]),
  core_tools_moved_at(bigint, bigint);
DROP INDEX change_by_tx;
DELETE FROM core_setting WHERE key = 'change_read';
