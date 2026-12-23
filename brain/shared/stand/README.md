# The stand

Throwaway test stand for the state core (node, link, fact; closure derived). This repository is the source; it runs on a build host, from a copy of this repository. It needs Docker and Python 3. It touches nothing else.

## One command
    stand/stand.sh run a2    # brings up a limited Postgres 16 container for this spike, runs it, removes the container
    stand/stand.sh all      # every spike
    stand/stand.sh ls       # last result of each
    stand/stand.sh clean      # remove anything the stand left
    stand/go.sh a3 a4      # same as run, detached (survives a dropped ssh); output in results/run-<spike>.out

## A spike = spikes/<id>-<name>/
- `RESULT.md` the question, the pass line, pass or fail, and the numbers with their conditions (written after the run).
- `PASS.md`   the question and the pass line, written BEFORE the first run. Never edited to fit a result; a changed line is a finding.
- `run.sh`    the test. Creates its own database(s), loads its own schema and data, runs, writes `$RESULTS/<ID>.json` (copied into the spike folder as `result.json`).
- `stand.env` optional: CPUS MEM SHM SB (shared_buffers) PGARGS MAXLIFE SYNC. Defaults: 6 CPUs, 14g, 4GB, synchronous_commit off.
- Each spike stands alone: its own schema file and data. It may copy text from another spike; it may not import or depend on it.
- At most a 30-minute slice. Bigger: cut it into <name>a, <name>b.

## What run.sh gets
PGHOST PGPORT PGUSER=spike PGPASSWORD=spike (superuser, TCP on 127.0.0.1) · `$PSQL` (psql inside the container; pipe SQL files to it:
`$PSQL -d mydb < schema.sql`, variables with `-v N=1000`) · `$PY` (venv python with psycopg 3 and psycopg_pool) ·
`PYTHONPATH=$LIB` so `from harness import connect, load, time_calls, pct, result, Checks, psql` works · `$RESULTS` · `$SPIKE`.

## harness (stand/lib/harness.py)
- `connect(db, user, password)` autocommit psycopg connection. `Checks()` with `.add(name, ok, detail)` and `.refused(name, fn, expect)`.
- `load(make, arg, conc, seconds, db, user, procs=16)` conc callers over up to 16 client processes; `make(arg, rnd) -> (sql, params)` top-level.
- `time_calls(fn, n)` one caller. `result(passed, headline, numbers, conditions, checks)`: passed True/False/None (None = a number, no pass line).

## The clean layout (copy from spikes/a1-three-tables/schema.sql)
node(id, body, rev, by, at) · link(src, dst, kind, until, by, at) PK (src, kind, dst), index (dst, kind, src) ·
fact(node, id, body jsonb, source, by, at) append-only · closure(node, kind, anc, paths) written only by the trigger on link.
Kinds: 1 member · 2 see · 3 change · 4 same-as · 5 in · 100+ plain. "all" is node 1, never stored in closure. A person is a node.
Access: a caller may see a node when a live `see` or `change` link goes from the caller, or any group the caller is a member of (closure kind 1), or "all",
to the node or any collection the node is `in` (closure kind 5). `change` includes `see`. Queries: spikes/a16-member-vs-in/queries.py (two kinds); spikes/a1-three-tables/queries.py (one kind).

## Rules
- Every number carries its source and conditions (result() records them). No number without them.
- Disk on the build host is 98% full: keep a spike's data under 8 GB; the container and its data are removed when the run ends.
- Never `pkill -f` with a pattern that could match another process on the build host (or your own ssh command). Kill by pid, or `./stand.sh clean`.
- the build host's disk cannot show durable-write speed: synchronous_commit is off by default and results say so.
- No model call on the build host. No machine is rented.
