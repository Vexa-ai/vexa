# Fixture · hubs (version 1)

Nodes with 10, 1,000 and BIG outgoing links, of which a caller may see all, a tenth or a thousandth. Made for `walk`.

| | |
|---|---|
| Generator | `gen.sql`, run with `-v BIG=<links on the largest hub>` |
| Seed | `setseed(0.12)` at the top of the generator, with no parallel workers and no synchronised scans. Every random number is drawn over `generate_series` or over a temporary table with no index, so the scan order cannot change between loads |
| Size used | BIG=100,000 (A12) |
| Shape | 9 hubs (3 sizes by 3 visible shares) and one hub the caller may not see; each target links to 2 of 50,000 second-step nodes, each of those to 2 of 50,000 third-step nodes (half visible); cycles; six routes by which a node is visible (direct, team, company, "all", inside a collection, inside a nested collection); three ways it is not; a collection of BIG members under 100 sub-collections and one of 1,000 |
| Ids | 64-bit integers. 1 "all" · 2 caller A · 3 caller S (few grants) · 4 someone else · 30 to 38 the hubs · 39 the unseen hub |
| Model | One `in` kind (kind 1) for membership and containment: the model before the split of 20 Nov. A two-kind version will be version 2 |
| Checksum | `CHECKSUM`: per size, row counts of node, link, fact, closure and a hash of a sorted sample |
| Load | `$FIXTURE load hubs <db> BIG=100000` after the spike's `schema.sql` |
| Used by | A12 |

This is A12's generator, moved here unchanged. The work plan's fixture table does not name it yet; it lists `many-groups` for A12, which A12 never used.
