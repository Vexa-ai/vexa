# steps

How a brain that already runs gets the database of a newer version. A new brain needs none of this: `create-database.sh` makes it
from the files as they are now.

## How it works

The files of `sql/` always say how the database should be. A step says how to get there from the version before.

```
a change of a file ──> a step <n>.sql ──> a line in the ledger ──> migrate applies what a brain lacks, in order
```

The ledger has one line for each version: the step's number and the hash of the files it leads to
(`create-database.sh --hash`: `order` and the files it names, so a renamed or a forgotten file changes it too).

For example, `core_find` gets faster. You edit `reading/find.sql` and run `steps/new-step "find by two fields" core_find`. It writes
`steps/120.sql`:

```sql
-- What         find by two fields
-- Access       nobody sees or changes anything they could not before
-- Way back     step 119's core_find, copied here as a new step
-- from_sql: <the hash of 119>
-- compat_min: 119
CREATE OR REPLACE FUNCTION core_find(...) ...        -- copied from reading/find.sql by new-step
```

`from_sql` is the hash of the version it starts from. `compat_min` is the oldest API that still runs on the result: the old API keeps
answering while the new one starts. Left out, it means only the new one does.

A step that changes a table people are writing to names it: `-- locks_alone: link queue_open` for a table nobody may read or write
meanwhile, `-- locks_shared: fact` for one that may be read. `migrate` takes them all before the first statement, or none
(`shared/deploy/sql/step-locks.sql`), so the step and the people never wait for each other in a circle.

## The tree

```
steps/
  README.md     this page
  ledger        every version: its number and its hash; the last line is the files as they are now
  new-step      writes the next <n>.sql with its header, copies the functions you name into it, adds the ledger line
  71.undo.sql   the way back of step 71, written out
  <n>.sql       one step. Kept while a brain that needs it still runs, then dropped; its ledger line stays
  parked/       a step taken out of the row before any brain ran it, and why
  leftovers     the tables, triggers, functions and settings a step no longer uses and leaves for the way back, until a later step drops them
```

Up to 118 the files had numbers and the hash went over them; those ledger lines are kept as they were. 119 is the step from
those files to these. A new brain starts at the ledger's last line.

## What always holds

- One step, one transaction, with a bound on how long it waits for a lock: it is applied whole, or the brain stays as it was.
- Forward only. A step that was applied is never edited; a mistake is mended by the next one.
- A brain made new and a brain moved here step by step are the same: the same tables, functions, rights and rules,
  beside what `leftovers` names.
- Applying is not done here: `shared/deploy/run/migrate` does it. On an empty database it calls `create-database.sh` and writes down the last step. A database with tables and no record of its version, one
  that is newer than these files, or one whose hash differs from the ledger's is refused.
