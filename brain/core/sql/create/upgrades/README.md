# upgrades

How a **Brain** that people use gets the database of a newer version, one step after another. A new **Brain** needs none of this: [create](../README.md) makes it from the files as they are now.

- **Concern:** to change a database that is in use.
- **Without it:** a newer version would need a new and empty **Brain**.
- **With the others:** [create](../README.md) gives it the hash of the files. [shared/deploy](../../../../shared/deploy/README.md) takes the steps at the start of a newer version.
- **Tried alone:** not yet, for there is no step. `core/tests/whole/same_base.py` is ready for the first: it makes the database as it was at the first line of the ledger, takes every step, and compares it with a new one.

## Searching gets faster

You change `core_find` in `reading/find.sql`. A new **Brain** has it at once. The **Brain** that Anna uses has it only by a step:

```
1  you run new-step "find by two fields" core_find      it writes 2.sql with the function in it, and a line in the ledger
2  you finish its head                                  who sees more than before, what the way back is
3  the new version starts                               the Brain takes every step it lacks, in order, and then lets people in
```

A step is taken whole or not at all: when it fails, the **Brain** stands at the step before.

**The way back is the version before.** It still works with the newer database, as long as the step says so in its head (`oldest_api`). When a step leaves something the older version cannot work with, that
number is raised by hand: then the older version refuses to start, and the head says so before the step is taken.

## The files

- [new-step](new-step): **writes the next step**.
- [ledger](ledger): **which steps there are**: for each its number, the hash of the files it leads to, and the name of the form.
- `<n>.sql`: **a step**. There is no `1.sql`: step 1 is what `create` made when this form was new.
- [form.sql](form.sql): **which form the database has**, the function `core_form()`.
- [step-locks.sql](step-locks.sql): **takes the locks** a step names, all before its first statement, or none.

## What always holds

- The files of `core/sql` say how the database should be, and a changed file needs a step.
- A step that has gone out is never changed. If the files change once more before that, take the step and its line in the ledger out, and write it again.
- A database that is newer than the version, that has another form, or that stands at the same step with other files is refused. [`to_this_version.py`](../to_this_version.py) asks this and takes the steps.
- The last act of a step says what the database is from now on: it writes `core_form()` anew. `new-step` puts it there.

**The first line of the ledger** holds sixteen noughts while no **Brain** of this form holds anything of worth: until then the files are changed and nothing else, and `new-step` refuses. A **Brain** for a trial is not
taken further, it is made anew. Whoever puts up the first real one writes the answer of `create --hash` there, in the same release.

This form is called `groups`: a **Right** stands in **Groups** alone. A **Brain** of a form before it has other tables, and no step leads from there to here: it is refused, and not one line of it is changed.
One of version 1.6 is moved into a new database by [core/move](../../../move/README.md). A trial is made anew, and people bring over what they wrote through the API, each by their own hand.

## The head of a step

```sql
-- What         find by two fields
-- Access       nobody sees or changes anything they could not before
-- Way back     the core_find of step 1, as one more step
-- from_sql: <the hash of the files of step 1>
-- oldest_api: 1
-- locks_alone:
-- locks_shared:
```

| In the head | |
|---|---|
| `from_sql` | the hash the database must be at. At another one the step is not taken |
| `oldest_api` | the oldest step whose API still works with the database after this one. `new-step` takes it over from the step before |
| `locks_alone` | tables nobody may read or write while the step works, with a space between |
| `locks_shared` | tables that may be read meanwhile, and not written |
