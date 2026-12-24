# Fixture · churn (version 1)

A seeded sequence of membership adds and removes, each with the outcome it must have (`ok` or `cycle`).

| | |
|---|---|
| Generator | `gen.py --seed 20261120 --nodes 2000 --ops 10000` |
| Seed | 20261120 (Python's seeded generator; no clock, no per-process hash) |
| Output | A tab-separated file: `add` or `del`, source, target, expected outcome |
| Checksum | `CHECKSUM`: line count and SHA-256 of the file |
| Load | `$FIXTURE load churn <file> seed=20261120 nodes=2000 ops=10000` |

It is the sequence spike A2 ran first. A2 used to ask the database whether an add closed a cycle; the generator now decides that itself with its own walk, so the database is checked against an independent answer.
