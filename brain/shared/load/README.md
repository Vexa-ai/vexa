# load

How fast one brain is, on made data, and which statement takes the time.

    python run.py <tree> --size small

A tree is the folder `brain` of a checkout. The run starts a database and an API of its own and removes them. It needs PostgreSQL 17 with
`pg_stat_statements` (its programs on the PATH, or their folder in `PG_BIN`) and the Python packages of `core/api/requirements.txt`.

## What it measures

| Part | What happens |
|---|---|
| `installs` | all packages, the same again, then one in a new version; first on an empty brain, then on a filled one |
| `cases` | every place that was slow once, alone, again and again ([`cases.py`](cases.py)) |
| `people` | everybody keeps a page open while 100 reads and 10 writes begin each second |
| `together` | what needs more than one hand: many kinds, a long history, two installs at once, large batches at once ([`together.py`](together.py)) |

`--filled <folder>` keeps a filled database for the next run, since a large one takes long to fill. `--packages <folder>` installs other packages than the examples. `--out` keeps the figures and the slowest statements of each part, and
[`compare.py`](compare.py) names what became slower between two such files.

**The machine is part of a figure.** Each line keeps the load of the machine (`busy`) and the time of one fixed calculation on it
(`yardstick`). Two figures compare only as far as their yardsticks do. A commit does not wait for the disk; the transactions are counted.

**A slow answer cannot hide.** In `people` a request begins when it is due, whether or not the ones before have ended, and its time
counts from then ([`arrivals.py`](arrivals.py)).

## The data

[`made.py`](made.py) writes the same rows for the same size ([`sizes.json`](sizes.json)) through the brain's own rules, each person as
themself: `small` has 100 people, `full` 1,000 and `large` 10,000.

## One thing closer

| Program | What it answers |
|---|---|
| [`phases.py`](phases.py) | where the time of one install goes, phase by phase: requests, database, API, the way there and back |
| [`old_records.py`](old_records.py) | how an install goes on a brain full of records older than the table of heads, before and after a step of the schema |
| [`step_time.py`](step_time.py) | how long one step of the schema takes on a filled brain |
| [`trace`](trace/README.md) | every request of an install, one line each |
| [`same_answer`](same_answer/README.md) | whether two brains answer the same |

## What it does not measure yet

The edge, the broker, hooks, automations and two APIs beside each other.

## Without a brain

    python test_load.py

[`same_answer/`](same_answer/README.md) is about answers, not speed: it asks two brains the same questions.
