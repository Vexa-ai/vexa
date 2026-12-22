# Fixture · core-company (version 1)

A small company on the promoted schema (`core/sql`): two link kinds, uuid ids, the rules, the record and the walls all on.

| | |
|---|---|
| Generator | `gen.sql` (after `fx.sql`), run by `load.sh <db>` once `core/install.sh <db>` has run |
| Loaded by | Role `core_app`, **through** the rules, the record and the walls. Each actor's rows are written with that actor as the caller. Nothing is loaded round a rule |
| Seed | `setseed(0.42)`; nothing in it is random. Every row is written out in `gen.sql` |
| Ids | Deterministic. `fx.id(n)` turns a counter into a uuid in the uuidv7 layout with a fixed base time: 48 bits = 1,700,000,000,000 ms + n; version 7; the remaining bits from `md5(n)` with the variant bits set. Same counters, same ids, every run. "all" is `00000000-0000-0000-0000-000000000001` |
| Names | Table `fx.cast (name, n, id)`: every node by name (`root`, `admin_a`, `member_10`, `dept_eng`, `page_10_0`, `folder_0`, `doc_0_1`, …) |
| Size | 87 nodes, 186 links, 591 facts (of which 72 written by people; the rest are the record), 44 closure rows |
| Checksum | `CHECKSUM`: counts of node, link, fact and closure, and a hash of every row (`checksum.sql` with `M=1`). Times and the value of end times are left out: they differ from run to run |
| Load | `$FIXTURE load core-company <db>` |

## The shape

- **People (17).** `root`, the first admin. Two admins. Twelve members, four to a department; member 13 is in two. An outsider. A contractor.
- **Groups.** One company. Three departments and an admins group, each a member of the company. A group holds `see` on itself and never `change`: its maker (`root`) holds `change`, written by the database, and the admins group is given `change` on the company and the departments.
- **Seeing each other.** Each member grants their department `see` on their own person node. Each admin grants the admins group the same.
- **Pages.** Three pages a member, with two facts each and two plain links. Five pages a department, which the department may change. A handbook the company may see. A public page ("all" may see). The outsider's private page.
- **Collections.** A folder per department, which the department may see, with two documents in it that nobody was granted directly. Engineering's folder is also in a library the whole company may see.
- **End times.** The contractor sees the handbook until 2099, and held a grant on an engineering page that ended in 2000.

## The stand-in for joining

A `member` link needs the right to change both ends, and nobody holds that on both a person and a group. The two-press join is not built yet. `fx.join` stands in for it: the group's maker lends the person `change` on the group for an hour, the person adds the link, the maker takes the loan back. All three writes go through the rules, and the record keeps them. **This is test data, not the design** (spike A16, finding 1).
