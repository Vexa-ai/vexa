# Fixture · many-groups (version 1)

The `people` shape plus cohorts of callers in exactly 3, 10, 50 and 200 groups, each group owning pages.

| | |
|---|---|
| Generator | `gen.sql`, run with `-v N=<people> -v COH=<people per cohort> -v GP=<pages per group>` |
| Seed | `setseed(0.42)` |
| Size used | N=10,000, COH=50, GP=200 (A3): 698 extra groups, about a third of each caller's groups reached by nesting |
| Checksum | `CHECKSUM` |
| Load | `$FIXTURE load many-groups <db> N=10000 COH=50 GP=200` after the spike's `schema.sql` |

This is A3's generator, moved here unchanged.
