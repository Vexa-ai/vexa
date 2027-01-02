# health

What is done every minute so that this **Brain** stays well, and whether it is.

- **Concern:** that nothing stays in a **Brain** that should not be there: what is over, and a fault that nobody noticed.
- **Without it:** old rows would stay for ever, and a **Group** without a **Keeper**, or a search that shows too much, would be found by the people it harms.
- **With the others:** it calls all the other folders of `core/sql`, and none of them calls it. The **Worker** has it do what is due, through the API. Whoever runs the **Brain** asks it for the report, by the commands of [shared/deploy](../../../shared/deploy/README.md) and of [server](../../api/server/README.md); so does [move](../../move/README.md), when the older **Nodes** are in.
- **Tried alone:** [tests/health.txt](tests/health.txt) is a story in which each fault is planted, seen and, where it can be, made good. [tests/health.py](tests/health.py) plays it, on a new database up to this folder. It reads all the others, so they are real.

## A Group that nobody keeps any more

By a fault of ours, the last **Keeper** of Acme lost the **Right** to keep it. Nobody may notice for months. The report says it the next time it runs:

```
groups_nobody_keeps       1      must be nought    every Group that has not ended, and who has a Right there
late_runs                 0                        runs that ended; the newest of each Automation stays, and one that failed has a term of its own
```

- **What must never be** has to be nought, and `run/verify` fails when it is not: a **Group** that nobody keeps, a name that leads nowhere, a **Group** the
  **Worker** got into, a write that was answered before it was kept, a **Worker** that is switched off: it says since when, and that what waits is lost after `change_keep_days`,
  an **Automation** that was put aside and does nothing: it says which and why, a key of the **Broker** that ends within five days: it says when.
- **What came with the move** is said and is no fault: `groups_nobody_kept_before`, the **Groups** nobody kept in the older **Brain** either. One more that nobody keeps is a fault.
- **What is late** begins with `late_`, then the name of a part of the upkeep, and is 1 when that one is a day behind. Then it does not run, or cannot keep up.
- **What could not be read** says so, and never counts as nought: somebody held the table, or the time was over.

How large the tables are PostgreSQL itself says.

## The files

- [upkeep.sql](upkeep.sql): **all that is done every minute**, a line each, and what of it is late.
- [report.sql](report.sql): **the report**, a function for each part.
- [made-from-the-truth.sql](made-from-the-truth.sql): **what is made from the rest, compared and made again**. Who is in what at any depth, who may find a **Node**, whether it has ended: all this is worked out from
  what people wrote and kept beside it, so that a search is quick. If it were wrong, Anna would find what was never meant for Anna. After a **Brain** was moved it is all made again and compared.

## What always holds

- Each part of the upkeep reads only what is due, and is a write of its own: one that fails holds up no other.
- No word that a person wrote stands in a report: only names of ours, and numbers.
- No part is left out because a **Brain** is large. Each is a question of its own, with two minutes of its own, and the one that goes through all **Nodes** takes a hundred thousand at a time.
- Two things are not compared, for nothing else keeps them: counts of what was used, and sums that an **Automation** wrote.

## Doors

What the API may call, it may as the **Worker** alone: `through` = `worker`, else `42501`. `core_reader` may call the two of the report and nothing else; the last two are run on the machine by whoever owns the database.

| Door | Who | Gives | Refuses |
|---|---|---|---|
| `core_upkeep_parts() returns SETOF text` | API | The parts of what is done every minute, in the order in which they are done | |
| `core_upkeep(part text, most int) returns int` | API | Does one. How many it did: as many as `most`, then there is more. NULL: another process is at it | `42501` |
| `core_tell_trouble(what text, count bigint DEFAULT NULL, names text[] DEFAULT NULL) returns void` | API | The one **Fact** of the **Worker**, `trouble`, on «all» for the **Keepers** of the Brain: once a day for each `what` | `42501` |
| `core_trouble(full_since timestamptz DEFAULT NULL) returns SETOF jsonb` | API | What `core_tell_trouble` said in the last two days, each `what` once: `{"what", "count"?, "names"?, "since"}`. With `full_since`, when the **API** heard that the disk is full, `disk_full` beside them: a **Fact** of it would find no room. To who does not keep the Brain nothing | |
| `core_report_parts() returns TABLE (part text, must_be_nought boolean)` | `core_reader` | The parts of the report, what matters most first | |
| `core_report(part text, after uuid DEFAULT NULL) returns TABLE (name text, value bigint, looked_at text, left_out boolean, go_on uuid)` | `core_reader` | One line a number. `looked_at` says what was read to know it. `go_on`: there is more. Ask again with it as `after`, and add up the values of one `name`; NULL: that was all. A line with `value` NULL has its reason in `looked_at`: with `left_out`, somebody held the table or the time was over, and it can be asked again; without, the reading itself failed. No word a person wrote stands in it | `22023` no such part |
| `core_check_made() returns TABLE (name text, differs bigint)` | the owner | How many differ from what they are made from, a line each: `ended`, `inside`, `holders`, and `links` (the links against the Facts about them). It reads the whole Brain | |
| `core_make_again() returns TABLE (name text, changed bigint, seconds int)` | the owner | Makes `ended`, `inside`, `holders` again, in this order, only what differs. Not `links`: there the database does not know which side is right | `55006` somebody else is connected |
