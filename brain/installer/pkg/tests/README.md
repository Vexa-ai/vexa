# pkg/tests

What the words of a package compile to, and what is refused. Each file runs on its own, from brain/, with no brain, and its first
lines say what it holds (`to_link_real_core_test.py` starts a real core, and is skipped where PostgreSQL is not); [`../../run_tests.py`](../../run_tests.py) runs them all. The tests of one folder of `pkg/` stand in that
folder's own `tests/`.

| File | What it is |
|---|---|
| `where.py` | where things are; makes `import pkg` work, and gives each run a home of its own |
| `in_memory.py` | puts packages in force on the stand-in brain, and says what an install would change |
| `moving.py` | the command that moves old values, given on that stand-in |
| `fake.py` | the brain in memory, where a package's tools run (`../../doubles/brain.py`) |
| `packages/` | `sample` and `feed`: small packages that use most of the words |
| `small/` | the smallest Base and Shell that Starter fits: what the verbs are tested on, and the page of `alone.py --page` |
| `full/`, `contrib/` | larger sets, for what packages do to one another |

A check of what one package says belongs beside that package, in its own `tests/` folder.

The tests read the installed releases from git: run them in a git work tree. In a bare copy (an export, an archive)
`seeded_public_test.py`, `used_range_test.py` and `verbs_test.py` stop with «is no git work tree and has no release.json».
