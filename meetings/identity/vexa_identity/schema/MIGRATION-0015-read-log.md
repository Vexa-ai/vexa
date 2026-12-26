# MIGRATION-0015: the read log

**Status:** in the SSOT model; `ensure_schema` applies it on a live database, in the convergence
transaction. It changes no row of another table, and the table stays empty until `READ_LOG_ENABLED` is on.

| Step | What | Lock |
|---|---|---|
| `read_log` | one new, empty table with six `ix_read_log_*` indexes | none on another table |
| `read_log_keep_rows` | a function, made again at each start | none |
| `read_log_rows`, `read_log_truncate` | two triggers on `read_log`, made once | on `read_log` alone |

- `read_log` has no foreign key, so deleting a meeting or an account leaves its rows.
- `keep_until` is written on each row as it is added. A row without one is never removed.
- The triggers hold for every login, the services' own too. The owner of the table and a superuser can switch a
  trigger off or drop the table.
- An earlier meeting-api and admin-api run on the new schema and do not touch the table. The new meeting-api with the
  log on needs the table, so this step runs before it, as every schema step does.

## Way back

Switching `READ_LOG_ENABLED` off stops new rows and keeps the ones there are. To go back a release, deploy the
previous images; they ignore the table, and nothing has to be undone. Nothing is written to the log while they run, and
rows past their age stay until this release runs again.

To take the schema out as well, export the rows first if they must be kept, because they go with the table:

```sql
DROP TABLE IF EXISTS read_log;                  -- its triggers and indexes go with it
DROP FUNCTION IF EXISTS read_log_keep_rows();
```

A login made for adding rows is dropped separately: `DROP OWNED BY <login>; DROP ROLE <login>;`. The next start of this
release's admin-api makes the table, the function and the triggers again, empty.

## Who may use the table

`read_log` is given, by the transaction that makes it, to each login that can delete a meeting (DELETE on `meetings`, or UPDATE on `meetings` with DELETE on `transcriptions`),
with at most SELECT, INSERT and DELETE as that login holds them on `meetings`. DELETE is the expiry's
(`DELETE FROM read_log WHERE ... keep_until <= now()`, when `READ_LOG_KEEP_DAYS` is set); the triggers still refuse
any row removed before its `keep_until`. A login that only reads `meetings`, or updates them and deletes no words, gets nothing. A later start gives
nothing. A login that only adds rows is given INSERT by hand.

| Rule | How | Enforced by |
|---|---|---|
| a row is not changed, nor removed before its age | the two triggers | `tests/test_read_log_pg.py` |
| rights only to logins that change meetings, once, and none by a later start | `hold_rights.grant_hold_tables` | `tests/test_hold_rights_pg.py` |
| a missing right stops the start before any change | `hold_rights.check_rights` | `tests/test_hold_rights_pg.py` |
| running the step again changes nothing | `CREATE OR REPLACE`; a trigger only when it is missing | `tests/test_read_log_pg.py` |
| a login with `INSERT` alone can add a row | the row's id is the writer's, no sequence is used | `tests/test_read_log_pg.py` |
| no unreviewed DB change | `meetings/shared/checks/seals/schema.json` re-sealed | `gate:db-schema` |
