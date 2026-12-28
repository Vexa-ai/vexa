# operating

What the people who run this brain set, and what they look at.

## How it works

An operator changes a setting and it is in force at once.
The report says whether the brain is well: every table made from others is compared with what it was made from. 0 is well.
Timing says why a write is slow, when somebody asks.
Statistics has PostgreSQL look again at the size of a table that grew large, after a large write.

None of them shows what is in a brain: names and numbers only.

## The tree

```
operating/
  README.md      this page
  settings.sql   how is this brain set up
  timing.sql     why is this write slow
  timing.sql how large each table is, looked at again after a large write
  report.sql     is it well
```

## Also in this folder

- `classes.sql` The class of every table of the core, and how its rows end. tests/done_static.py refuses a CREATE TABLE in sql/ that has no row here.
- `made.sql` The register of made tables: every table whose rows are made from the truth (node, link, fact) and can be made again from it.
