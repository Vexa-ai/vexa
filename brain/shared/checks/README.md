# Checks

One command says whether a change is sound. Run it from `brain/`:

```
shared/checks/check
```

```
ok    contract goldens            2s  link names: 0 checked, 0 wrong
-     chart                           not run, needs helm
FAIL  schema steps                0s  shared/checks/gates/schema_steps.sh
      core/sql changed without a step, or the ledger of steps has a hole (core/sql/steps/README.md)
      | FAIL the ledger ends at ...
```

It has three depths. Each runs the one before it too.

| Command | What it adds | Needs |
|---|---|---|
| `check` | the seal, the contracts, the unit tests, the chart, the gates | the packages of `core/api/requirements.txt` and `settings/quality.txt`, helm |
| `check full` | every test of `core/tests` on a throwaway PostgreSQL 17 ([`core_suite.sh`](core_suite.sh)) | Docker |
| `check release` | the image starts ([`imagecheck.sh`](../deploy/proofs/imagecheck.sh)) | Docker |

A change lands on `PASS (release)`. A part whose tool is missing is not run, and then the check ends with `NO PASS` and exit code 3. A
failure does not stop the parts after it, so one run shows everything; only a broken seal does, since then it is not known what is checked.

One part, by the start of its name, the API's tests whose path holds a word, or one test of the core suite; none is ever a pass:

```
shared/checks/check fast quality
python3 core/tests/api/run.py signin
CHECK_ONLY="55 packages/release_checks" shared/checks/core_suite.sh
```

## What is here

- [`parts`](parts): what `check` runs, in order: a name, its depth, what it needs, the command, and what it means when it is red.
- [`gates/`](gates/README.md): what no part of the brain can see by itself.
- [`settings/`](settings/README.md): the lists and the pinned tools the gates read.
- [`seals/`](seals/README.md): the recorded state they compare with.
- `core_suite.sh`: the core's tests on the stand; it writes `results/check.json`.
- `nightly`: every line of the core's plan that has a check, with one scoreboard.

A new test of the core in a folder that `core/tests/runner/tests` lists, or named `core/tests/api/**/test_*.py`, is found by itself. Any other new test needs its two lines in `parts`.
