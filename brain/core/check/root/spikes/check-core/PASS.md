# check · the promoted core

**Question.** Does everything promoted into `core/` hold, from fixtures, on a fresh stand?

**Pass line.** Every test in `core/tests/` passes: every check in every file holds. One failing check fails the whole run.

This folder is not a spike. It exists so that `./check` can run through `stand/stand.sh` without copying the stand's code:
`core/check/root` looks like a repository root to the stand (its `stand`, `fixtures`, `results` and `.venv` are links to the real ones).
