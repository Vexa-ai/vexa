# steps

How a brain that already runs gets the database of a newer version. A new brain needs none of this: `create-database.sh` makes it
from the files as they are now.

## How it works

The files of `sql/` always say how the database should be. A step says how to get there from the version before.

```
a change of a file ──> a step <n>.sql ──> a line in the ledger ──> migrate applies what a brain lacks, in order
```

The ledger has one line for each version: the step's number and the hash of the files it leads to
(`create-database.sh --hash`: `order` and the files it names). Its first line is step 1, named `whole-1` (core_schema() says the same), the schema the steps begin from; there is no
`1.sql`. A brain made before step 1 is not moved by steps: `migrate` refuses it and names `carry`, which copies its records into a
new database made from these files, checks every made table, and leaves the older database whole (`../carry`).

For example, `core_find` gets faster. You edit `reading/find.sql` and run `steps/new-step "find by two fields" core_find`. It writes
`steps/2.sql` with the function copied from the file, and a header you finish:

```sql
-- What         find by two fields
-- Access       nobody sees or changes anything they could not before
-- Way back     step 1's core_find, copied here as a new step
-- from_sql: <the hash of 1>
-- compat_min: 1
```

`from_sql` is the hash of the version it starts from. `compat_min` is the oldest API that still runs on the result: the old API keeps
answering while the new one starts; new-step writes the step before, and you lower nothing, only raise it when the old API breaks.
A step that changes a table people are writing to names it: `-- locks_alone: link` for a table nobody may read or write meanwhile,
`-- locks_shared: fact` for one that may be read. `migrate` takes them all before the first statement, or none.

## The tree

```
steps/
  README.md     this page
  ledger        one line a version: step, hash
  new-step      writes the next step and its ledger line
```
