# Fixture · writes (version 1)

The writes A6 attempts against the write rules, allowed and refused, with the outcome each must have. Data, not code: one JSON line per case.

| Set | File | Cases | Used by |
|---|---|---|---|
| `a6` | `a6.jsonl` | 81: 59 refused writes, 22 other checks (positive cases, races, end state) | A6 (`test.py`) |
| `a6-ext` | `a6-ext.jsonl` | 41: 16 refused, 24 accepted, 1 end-state check | A6's extension (`test_ext.py`): who may add and end a link |

| | |
|---|---|
| Each line | `id` (w01… a write, c01… a check, in the order they run), `kind` (refused, accepted, check), `name`, and for a single statement: `caller`, `statement`, `expect`, `params` |
| Expected outcome | `refused: <text the database's message must contain>` · `accepted` with `rows` · `holds` for a check |
| Seed | None. The plan calls this "a seeded set"; it is not random at all: every case is hand-written, and the 80 races (50 of two editors, 30 closing a cycle) are fixed loops |
| Checksum | `CHECKSUM`: per set, the counts and the SHA-256 of the file |
| Load | `$FIXTURE load writes "$PWD/test.py" set=a6`. It loads nothing; it reads the test's source and fails unless the test tries exactly this list |
| Needs | Nothing: A6 builds its handful of nodes itself, through the application role. The plan says "on `people`"; A6 never used `people` |
| Used by | A6 |

What stays in the spike: everything that runs. The set-up, the statements, the races, the two-transaction cases and the cost measurement are code in `test.py` and `test_ext.py`. 8 of the 59 refused cases and all 22 checks are not one statement (a race, two transactions, a function): for those the fixture holds the id, the name and the expected outcome only. The fixture is made from the source by `../cases.py`, and the load step refuses to start the spike if the two differ.
