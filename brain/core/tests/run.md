# core/tests/run

One command for every test of the core (`core/tests`) and the installer (`installer/tests`, `installer/pkg/tests`):

    PY=<python with psycopg 3> core/tests/run [--only <folder or file>]... [--jobs N] [--pg host:port] [--json file]

Run from `brain/`, on a Docker host, not on a workstation.

- **The database.** Starts one Postgres 17 (`postgres:17.12`) on tmpfs with fsync off, labelled `core-tests-run=<8 hex>`,
  removed at the end (and after 15 minutes whatever happens). `--pg host:port` takes one already running instead (user and
  password `spike`).
- **The schema once.** `core/sql/create-database.sh --tables core_template`, the password of `core_app` and `fills_on` set,
  then marked a template. `lib.fresh_db(name)` is then `CREATE DATABASE … TEMPLATE core_template` and gives the same two
  answers as before: (owner connection, application connection). Run alone, without the runner, `fresh_db` loads the
  schema itself as before.
- **Side by side.** Each file is its own process; `--jobs` at once (default: one a core, at most 64: at 128 the crowd alone kills files that pass at 32; `RUN_JOBS` sets it too).
  In its own throwaway base alone the runner lifts `core_app`'s connection limit (`CORE_APP_CONNECTIONS=-1`, kept when a test
  installs the schema again). Each file gets its own `RUN_TAG`, which `lib` appends to every database name it is given, so two
  files that both say `fresh_db("t")` never meet.
- **Limits.** A file gets 60 s when more than 16 run at once (30 s otherwise); the files of [slow.txt](slow.txt), slow by themselves, get 150 s and
  start first. A file over its limit is killed and counted failed; the whole ends at 180 s (`--limit`) and names what did not run.
- **The answer.** One line a file only for a failure or a pass over 10 s (`--slow`), then
  `passed N, failed N, not run N, seconds N`. Exit 0 only when every file ran and passed. `--json` writes the same with a row
  per file, for the checks (`shared/checks/parts`, `nightly`).
- A test file is any `*.py` under the two folders but helpers (`lib.py`, `client.py`, …) and names starting with `_`.
