# Fixture · core-people (version 2)

N people in the `people` shape (spike A1's), on the promoted schema (`core/sql`): two link kinds, uuid ids, every trigger on.

| | |
|---|---|
| Generator | `load.sh <db> N=<people>`, once `core/install.sh <db>` has run: `gen.sql` (after `fx.sql`) makes the people and their groups; `pages.sql` the people's own pages, in eight sessions at once, a range of people each; `rest.sql` the teams' pages, the grants and the plain links |
| Loaded by | The owner role, in bulk, **with every trigger on**: each actor's rows are written with that actor as the caller, so the write rules, the closure trigger and the record all run. Only the walls are not in the path (the owner bypasses them). `core/tests/07_speed.py` then proves the loaded data satisfies every rule |
| Record | Present, not skipped: every node and link written here left its record facts, like any other write |
| Seed | `setseed(0.42)` in `gen.sql` and `setseed(0.43)` in `rest.sql`, each in one session; `pages.sql` draws nothing at random |
| Ids | Deterministic. `fx.id(n)` turns a counter into a uuid in the uuidv7 layout with a fixed base time: 48 bits = 1,700,000,000,000 ms + n; version 7; the remaining bits from `md5(n)` with the variant bits set. Counters as in `people`: person p = 1+p, team t = N+1+t, then companies, own pages, team pages (`fx.meta` holds the bases). Ids sort by counter, so "newest first by id" lists pages before people, as in A1. "all" is `00000000-0000-0000-0000-000000000001` |
| Size recorded | 10,000 |
| Shape | N/400 teams of 20; ten teams to a company; 50 pages a person; 500 pages a team; 4 facts per own page; 60 plain links a person; 1% of pages public; 2% with 3 to 5 extra grants |
| Size at 10,000 | See `results/check.json` (test `07_speed`, `numbers.data`) |
| Checksum | `CHECKSUM`: per size, counts of node, link, fact and closure, and a hash of every 97th row by a hash of its id (`checksum.sql` with `M=97`). Times, the value of end times, and the numbers of facts and links are left out: the sessions of `pages.sql` take those in any order |
| Load | `$FIXTURE load core-people <db> N=10000` |

## What differs from `people`

- **Two kinds.** Membership is `member` (kind 1). Nothing is `in` a collection here; `core-company` has collections.
- **Who holds what.** A team sees itself and never changes itself. A company and its ten teams are made by the company's first person, who therefore holds `change` on them. A team page is made by a team member and then granted to the team with `change`. Each member grants their team `see` on their own person node.
- **Joining.** Through `fx.join`, the stand-in described in `core-company/README.md`: a loan of `change` for the length of one write. Test data, not the design.
- **Facts.** Besides the 200 facts a person that `people` has, every node and link carries its record facts.
