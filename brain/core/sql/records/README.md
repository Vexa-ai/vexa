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
  README.md          this page
  tables.sql         the three tables, and what is kept beside them
  ids.sql            how a record gets its id, and how a body and a name are read
  nesting.sql        what is inside what, at any depth
  ends.sql           how a record ends, and comes back
  owners.sql         records that end with another one
  earlier-texts.sql  the body before each edit, kept once, whole (node_rev)
  record-facts.sql   the facts the database writes for every create, edit and link
  fact-guards.sql    whose word a fact may be, and why it was written
  signed.sql         the records the core writes for a caller: a signed act, a confirm
  receipts.sql       one write applies once
  link-replay.sql    the links as the facts alone tell them: an audit view
  keys.sql           names that lead to a record, and who may make one at a name
  erase-set.sql      what an erase takes: what is the person's alone
  erase-heirs.sql    what an erase leaves: who takes a maker's place, what nobody may change any more
  life.sql           the head of a record: kind, size, state, edits, last use; and its hands, asked of its facts
  life.sql           the day a record was last used
  hand-over.sql        the few functions that may write the core's own history; loaded near the end
```

Whether somebody may do any of it is not decided here: that is [`access/`](../access/README.md).
