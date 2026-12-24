# Fixture · people (version 3)

N people in the first spike's shape, on the clean layout (node, link, fact; closure built by the trigger as the links load).

| | |
|---|---|
| Generator | `gen.sql`, run with `-v N=<people>` |
| Seed | `setseed(0.42)` for the word pools (identical in every load); every link choice is a hash of the row's own keys (`pg_temp.r`), so no choice depends on the order the database visits rows |
| Sizes used | 1,000 · 10,000 · 50,000 (A1) |
| Shape | N/400 teams of 20; teams inside companies; 50 pages a person; 500 pages a team; 4 facts per own page; 60 plain links a person; 1% of pages public; 2% with 3 to 5 extra grants |
| Ids | 64-bit integers. "all" is node 1; person p is node 1+p |
| Checksum | `CHECKSUM`: per size, row counts of node, link, fact, closure and a hash of a sorted sample |
| Load | `$FIXTURE load people <db> N=1000` after the spike's `schema.sql` |

This is A1's generator, moved here unchanged. It uses one `in` kind for membership (the model before the split of 20 Nov); a fixture for the two-kind model will be version 2.

## Versions

- **3** (20 Nov 2026): every link choice is a hash of the row's keys instead of `random()`. Version 2's pinning of scan order was not enough: two loads at 10,000 people still differed (1,165,556 against 1,165,661 links), because the order random numbers are drawn in follows the plan. Same shape and same proportions as before; not the same rows as version 1. Nodes and facts are unchanged.

- **2** (20 Nov 2026): scan order pinned on the two statements that need it (a first attempt switched index scans off for the whole load and slowed the triggers and key checks to a crawl). Version 1 loaded at 10,000 people twice gave identical nodes and facts but 44,830 different links: the planner chose a sequential or an index scan depending on when automatic statistics ran, and the seeded random numbers fell on different rows. The stand's checksum caught it. Results measured on version 1 at 10,000 and 50,000 people (A1 runs 1 to 3) are on data of the same shape but not the identical rows; A1 is re-run on version 2.
- **1**: A1's generator moved unchanged.
