# MIGRATION-0014: legal holds and ages of meetings

**Status:** in the SSOT model; `ensure_schema` applies it on a live database, in the convergence
transaction. It changes no row, and nothing is deleted by age until somebody sets an age.

| Step | What | Lock |
|---|---|---|
| `legal_holds`, `retention_policies` | two new, empty tables | none on another table |
| `ix_legal_holds_in_force` | an index on the empty `legal_holds` | none on another table |
| `meeting_held`, `account_held`, `refuse_held_meeting_delete` | three functions, made again at each start | none |
| `meetings_legal_hold` | a `BEFORE DELETE` trigger on `meetings`, made once | `SHARE ROW EXCLUSIVE` on `meetings`: writes wait, reads do not. A catalog change, tried for 500 ms and then again later (`locks.py`) |

- The services ask the same function the trigger asks, so there is one answer to "is it held".
- The function takes an advisory lock shared, and placing a hold takes it alone. A deletion that has looked is
  finished before the hold is placed; one that looks later sees the hold.
- Without the tables or the functions the question fails, and a deletion that cannot ask is refused. So
  this step runs before the new meeting-api, as every schema step does. An earlier meeting-api and admin-api
  run on the new schema.
- The trigger guards the row of the meeting. The words, the recordings and the raw sound are guarded by
  meeting-api, which asks before it deletes them. `TRUNCATE` fires no row trigger.

## Way back

Deploy the previous images. They ignore the tables, and nothing has to be undone. **They also ignore the
holds:** the previous meeting-api deletes the words and files of a held meeting when it is asked to; only the
row stays, by the trigger. Do not go back while a hold is in force, unless deletions are stopped in another way.

An account whose meetings are held cannot be deleted by the previous admin-api either: its transaction
fails on the trigger and is undone, after the previous meeting-api has already erased the words and files.

To take the schema out as well, in this order, because the trigger needs the functions and they need the table:

```sql
DROP TRIGGER IF EXISTS meetings_legal_hold ON meetings;
DROP FUNCTION IF EXISTS refuse_held_meeting_delete();
DROP FUNCTION IF EXISTS account_held(integer);
DROP FUNCTION IF EXISTS meeting_held(integer, integer, text);
DROP TABLE IF EXISTS legal_holds;          -- the record of every hold goes with it
DROP TABLE IF EXISTS retention_policies;
```

The next start of this release's admin-api makes them again, empty.

| Rule | How | Enforced by |
|---|---|---|
| a held meeting's row cannot be deleted by any path | the trigger | `tests/test_legal_hold_pg.py` |
| running the step again changes nothing | `CREATE OR REPLACE`; the trigger only when it is missing | `tests/test_legal_hold_pg.py` |
| no unreviewed DB change | `meetings/shared/checks/seals/schema.json` re-sealed | `gate:db-schema` |
