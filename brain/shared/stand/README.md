# The stand

A throwaway PostgreSQL for a test: one command starts it with fixed limits, runs the test, records the result and removes it. It needs
Docker and Python 3, holds only made data and touches nothing else.

The core's tests run on it. From `brain/`:

```
shared/checks/core_suite.sh                              every test, and the verdict
core/tests/runner/root/stand/stand.sh run check          the same run, without the verdict
core/tests/runner/root/stand/stand.sh ls                 the last result
core/tests/runner/root/stand/stand.sh clean              remove every container of the stand on this host, other people's runs too
core/tests/runner/root/stand/go.sh check                 detached, so it outlives a dropped connection; output in results/run-check.out
```

It is called through [`core/tests/runner/root`](../../core/tests/runner/root/README.md) because it reads the tests (`spikes/`) and keeps
`results/` and `.venv/` in the folder above the path it was called by.

## What is here

- `stand.sh`: starts the database, runs a test on it, removes it. `KEEP=1` leaves the container up to look inside; it still removes itself
  after `MAXLIFE` seconds.
- `go.sh`: the same, detached.
- `fixture.sh`: loads a named data set and compares its checksum, so that two runs start from the same data.
- `harness.py`: what a test in Python imports: connect, load with many callers, time one, record checks and the result.
- [`fixtures/`](fixtures/README.md): the data sets.

## A test for the stand

A folder `core/tests/runner/root/spikes/<id>-<name>/` with:

- `PASS.md`: the question and the line it must pass, written before the first run.
- `run.sh`: the test. It writes `$RESULTS/<ID>.json`, which is copied beside it as `result.json`.
- `stand.env`, if the limits differ: `CPUS` (6), `MEM` (14g), `SHM` (2g), `SB` for shared_buffers (4GB), `PGARGS`, `MAXLIFE` (7200), `SYNC` for
  synchronous_commit (off), `PGIMG` (`postgres:17.12`, the version the schema seal is recorded on).

`run.sh` gets the address in `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD`, and:

| Name | What it is |
|---|---|
| `PSQL` | psql inside the container; pipe a file to it: `$PSQL -d mydb < schema.sql` |
| `PY` | the Python with the packages of `core/api/requirements.txt` |
| `FIXTURE` | `fixture.sh`: `$FIXTURE load <name> <database> N=1000` |
| `LIB` | this folder, on `PYTHONPATH`, so `import harness` works |
| `RESULTS`, `SPIKE` | where results go; the id in upper case |

Commits do not wait for the disk (`SYNC=off`), so nothing timed here says how fast a durable write is.
