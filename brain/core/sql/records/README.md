# records

What a brain holds, and what is always true of it. Everything else in the core is made from here.

## How it works

Three tables:

```
node    a record: a person, a meeting, a task, a group
link    how two records are tied, rights included
fact    what happened to a record: only added, never changed
```

Every change of a node or a link leaves a fact: who and when. The database writes it, never the application.
A record is not deleted, it is ended: lists leave it out, its history stays, and the end can be undone.
Erase is the one exception: a person removes themself and what was theirs alone.

For example, renaming a task writes a new revision of its node and one fact that says who did it.
Someone who still holds the old revision is refused when they save, so no edit is lost in silence.

## The tree

```
records/
  README.md     this page
  tables.sql    the three tables, and what is kept beside them
  ids.sql       how a record gets its id, and how a body and a name are read
  keys.sql      names that lead to a record, and who may make one at a name
  nesting.sql   what is inside what, at any depth
  history.sql   who changed what, and when; whose word a fact is
  ends.sql      how a record ends, and comes back
  owners.sql    records that end with another one
  erase.sql     how a person removes themself for good
  writers.sql   the few functions that may write the core's own history; loaded near the end
```

Whether somebody may do any of it is not decided here: that is [`access/`](../access/README.md).
