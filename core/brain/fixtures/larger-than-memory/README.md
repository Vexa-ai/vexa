# Fixture · larger-than-memory (version 1)

The `people` fixture at a size that does not fit in the memory the database is given, plus the limits that make it so.

| | |
|---|---|
| Generator | `../people/gen.sql` (whatever version `people` is at; version 2 when this was recorded), run with `-v N=64000`. No copy is kept here |
| Seed | `setseed(0.42)` with the scan order pinned, as in `people` version 2 |
| Limits | `limits.env`: measure in 2 GB for the whole container, `shared_buffers` 512 MB; load with 14 GB |
| Size used | N=64,000: 4.6 GB on disk, 2.3 times the 2 GB limit (A4) |
| Checksum | `CHECKSUM`: the size and the limits in the key; row counts of node, link, fact, closure and a hash of a sorted sample |
| Load | `$FIXTURE load larger-than-memory <db>` after the spike's `schema.sql`. It refuses to load if `shared_buffers` is not the fixture's |
| Used by | A4 |

A4's own generator was byte for byte the `people` generator, so this fixture is a wrapper and A4's copy is removed. The spike loads under the 14 GB limit and cuts the container to `MEASURE_MEM` before it measures (its `run.sh` reads the value from `limits.env`); the limit in force is read back and recorded by the test.

**Not yet verified** (20 Nov 2026 15:54Z). One recording run on `people` version 2 was in progress when the work stopped; if it finished, `CHECKSUM` on the build host holds its line (recorded once), and nothing has loaded it a second time. A4's result was measured on its own copy of the `people` version 1 generator.
