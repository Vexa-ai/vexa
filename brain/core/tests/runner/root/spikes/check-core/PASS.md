# check-core · every core test on a fresh stand

**Question.** Does everything in `core/` hold, from fixtures, on a fresh stand?

**Pass line.** Every test in `core/tests/` passes: every check in every file holds. One failing check fails the whole run.

This folder is not a spike. It exists so that `shared/checks/check` can run through `shared/stand/stand.sh` without copying the stand's code:
`core/tests/runner/root` looks like a repository root to the stand (its `stand`, `fixtures`, `results` and `.venv` are links to the real ones).
