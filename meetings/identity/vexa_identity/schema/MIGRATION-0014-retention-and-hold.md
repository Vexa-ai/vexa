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

## Who may use the tables

The start checks its own rights first and changes nothing when one is missing: CREATE on the schema, ownership of
each function it replaces, and TRIGGER on `meetings` while the trigger is not made. It stops with a message naming
the right, the object and the statement to give, for example `GRANT TRIGGER ON meetings TO <identity login>;`,
given by the owner of `meetings`.

In the transaction that makes `legal_holds` and `retention_policies`, and only on the tables that transaction made, the
start gives them to each login that can delete a meeting: one that may DELETE `meetings` (a plan's row), or that may
UPDATE `meetings` and DELETE `transcriptions` (a finished meeting's words removed, its row kept); from that table's own
grants, its owner included. It gives only the rights that login holds on `meetings`: `legal_holds` at most SELECT, INSERT, UPDATE and its id sequence; `retention_policies` at most
SELECT, INSERT, UPDATE, DELETE. A login that only reads `meetings`, or updates them and deletes no words, gets nothing, and PUBLIC nothing. A later
start gives nothing, so a right taken away stays taken away. Tables made by an earlier start that gave no rights
keep none: meeting-api's `/ready` then answers 503 with the statements their owner gives (read_log's too), no wider than the start would give, and is ready once given.

A meeting-api process that has once been ready and then loses a right on these tables stays in service: writes that ask
the legal hold are refused (503), the loss is logged as an error, and `/health` says it. A process that has never been able to read them
stays not ready, and so does one that restarts after the right was lost, until the right is given back.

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
| rights only to logins that change meetings, once, and none by a later start | `hold_rights.grant_hold_tables` | `tests/test_hold_rights_pg.py` |
| a missing right stops the start before any change | `hold_rights.check_rights` | `tests/test_hold_rights_pg.py` |
| running the step again changes nothing | `CREATE OR REPLACE`; the trigger only when it is missing | `tests/test_legal_hold_pg.py` |
| no unreviewed DB change | `meetings/shared/checks/seals/schema.json` re-sealed | `gate:db-schema` |
