# Fixture · changes (version 1)

A seeded sequence of link changes: adds, removes and end-time changes, over four link kinds.

| | |
|---|---|
| Generator | `gen.py --seed 20261120 --nodes 300 --ops 2000` |
| Seed | 20261120 (Python's seeded generator; no clock, no per-process hash) |
| Output | A tab-separated file: `add`, `del` or `until`; caller (2, 3 or 4); source; kind (1 in, 2 see, 3 change, 100 plain); target; end time (empty = none); counted (1, or 0 for an end-time update that sets the value the link already has) |
| Size used | 300 nodes (ids 1000 to 1299), 2,000 changes: 1,156 adds, 710 removes, 134 end-time changes, plus 74 updates that change nothing (2,074 lines) |
| Checksum | `CHECKSUM`: line count and SHA-256 of the file |
| Load | `$FIXTURE load changes <file> seed=20261120 nodes=300 ops=2000` |
| Needs | The nodes 1000 to 1299 and the callers 2, 3, 4 to exist; the spike creates them |
| Used by | A7 |

The plan gives A7 the `churn` fixture. `churn` holds only membership adds and removes; A7's run mixes grants, plain links and end-time changes, so it keeps its own sequence, moved here. It is A7's generator with its choices unchanged: the same seed gives the same 2,000 changes A7 first ran (same counts: 1,156, 710, 134). A7's four concurrent writers (seeds 11 to 14, 500 attempts each on 25 nodes) stay in the spike: their order depends on timing, so no file can fix it.
