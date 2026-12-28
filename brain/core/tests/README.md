# tests

What the core promises, one file for each promise. A test is named for what must hold.

The folders are named as the folders they check, so the test of a thing is where you look for it. The page of a folder lists its promises.

```
tests/
  README.md     this page
  loading/      the files make a brain, move an older one, and say truly what the API may do
  access/       who may see and change what
  records/      what a record remembers
  reading/      the answer is right and complete
  packages/     a release becomes what is in force
  work/         work is done once, within its bounds
  speed/        it stays fast when it is large
  api/          the API's own code, one folder for each folder of core/api
  run           runs every test side by side on one throwaway Postgres 17 ([run.md](run.md))
  *.py          tests of the API's own code and the helpers the tests share, listed below
```

Tests of the API's own code alone, with no database:

- `unit_codegate_test.py`: the code gate allows its one use of `signal` and refuses every other.
- the op and condition tests are in `api/language/`, the worker's in `api/runs/`.

A static check, with no database:

- `done_static.py`: the core names no package, and no core module grows past its line limit; `done_static.json` holds its lists.

Helpers:

- `lib.py`: what the tests share: a fresh database, people, and acting as one of them.
- `lc.py`: the same for a record's and a person's life in a brain, up to the erase.
- `kind_node.py`: one node with 40,000 facts, a few of a rare kind.
- `land_reads.py`: a setup of kinds, and how often landing them reads the node table whole.
- `api_text.py`: the API's source by folder, for a test that runs the very statement the API runs.
- `client.py`: a small HTTP client for the API, shared by its tests and by the script that fills a stand.
- `shapes.py`: the statements of a gated read and a gated list.

Every test acts the way the product does: as the application's login, with a person as the caller. The owner is used only to prepare a case and
to compare. Each test makes a database of its own.

A mistake that was found once becomes one more case in the test of the promise it broke.
