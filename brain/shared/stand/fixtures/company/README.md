# Fixture · company (version 1)

One company group with departments inside it, two admins, members and an outsider. Small, on the two-kind model.

| | |
|---|---|
| Generator | `gen.sql`, run with `-v D=<departments> -v M=<members per department>` |
| Seed | `setseed(0.2011)`, drawn over temporary tables with no index, so the order cannot change between loads: it picks who is in a second department, and the amounts in the facts |
| Size used | D=8, M=12 (I4): 96 members, 2 admins, 1 outsider |
| Model | Two kinds. `member` (kind 1) is followed upward from the caller: person → department → company. `in` (kind 5) is followed upward from the node: document → folder |
| Groups | A group never holds `change` on itself. Its creator does (admin A for the company, the head for a department; admin B and admin A also hold it where they administer). The group holds `see` on itself |
| Members | Each member is a `member` of their department, and has granted the department and the company `see` on their own person node. About one in ten is in a second department too |
| Collections | The company handbook (5 pages, the company sees it, one page is public) and one folder per department (5 documents, the department sees it, its head may change it). 2 facts on every page and document |
| Private | Two private pages per member, and two for the outsider. The outsider is in no group and holds no grant |
| Ids | 64-bit integers; the layout is in the first lines of `gen.sql`. "all" is node 1 |
| Checksum | `CHECKSUM`: per size, row counts of node, link, fact, closure and a hash of a sorted sample |
| Load | `$FIXTURE load company <db> D=8 M=12` after a two-kind schema (for example `spikes/a16-member-vs-in/schema.sql`) |
| Used by | I4. Planned: B1, B3 to B7, B11, I1, G2, G3, U1 to U3 |

The data is loaded by the owner, so the "change on both ends" rule for `member` and `in` links is not exercised by loading it; the rows are what that rule would have allowed. It leaves a `meta` table (ids and sizes) with no grant: the spike grants what its roles need.
