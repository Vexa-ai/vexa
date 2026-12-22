# Fixture · stream (version 1)

A steady stream of facts onto one node: the starting data, and the schedule of what is written when.

| | |
|---|---|
| Starting data | `gen.sql`, run with `-v BG=<background nodes>`: a hot node (100) with 50 facts, a quiet node (101) with 4, BG other nodes with 20 facts each, one caller (2) who may change the hot and quiet nodes and reads the rest through a team |
| Schedule | `schedule.py --rate 500 --dur 600 --writers 4`: fact j is due j/rate seconds after the start, sent by writer j mod 4, with `seq` j, `amount` j mod 1000 and a fixed `note` |
| Seed | None needed: neither part makes a random choice |
| Size used | BG=50,000 (1,000,000 background facts), RATE=500, DUR=600: 300,000 facts onto one node in 10 minutes (A14) |
| Checksum | `CHECKSUM`: row counts and a sample hash of the starting data, the parameters, and the SHA-256 of the whole schedule |
| Load | `$FIXTURE load stream <db> BG=50000 RATE=500 DUR=600` after the spike's `schema.sql` |
| Used by | A14. Planned: I3 |

The starting data is A14's generator, moved here unchanged. The schedule is a rate, not rows: A14's `test.py` still computes each fact from its number with the same formula (its `writer_proc`), and paces the writers by the clock. `schedule.py` is that formula written down once, so the checksum can cover it. If the two ever differ, the fixture is wrong, not the spike: A14's result was produced by `test.py`.

What the fixture does not fix: the readers' timing, the background readers (4 connections, seeded 0 to 3, 25 reads a second each), and when autovacuum runs. Those are the measurement.

Checksum: recorded once (20 Nov 15:29Z, A14 re-run 1). A second load (A14 re-run 2) was running when the work stopped; whether it verified is in `results/run-a14-verify.out` on the build host.
