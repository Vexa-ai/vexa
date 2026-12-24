# Fixture · hostile (version 1)

The statements an outsider tries against the database's own walls, and the rightful statements that must still work. Data, not code: one JSON line per statement.

| Set | File | Statements | Used by |
|---|---|---|---|
| `a9` | `a9.jsonl` | 58 hostile, 32 rightful | A9 |
| `a9b-1` | `a9b-1.jsonl` | 58 hostile, 32 rightful: A9's list in A9b's wording (two names shortened; same statements) | A9b part 1 |
| `a9b-2` | `a9b-2.jsonl` | 67 hostile, 45 rightful: the list after the both-ends rule and the member/in split | A9b part 2 |

| | |
|---|---|
| Each line | `id` (h01… hostile, r01… rightful, in the order they run), `kind`, `name`, `caller` and `role` (who tries it), `statement`, `expect`, `params` |
| Roles | outsider = person 9000, in no team · owner = person 1, the victim · teammate = person 2, same team · no-caller = no caller set |
| Expected outcome | hostile: `none` (a read returns no row) · `zero` (a write touches no row, or is refused) · `refused` (must raise) · `count0` (a count of 0). rightful: the number of rows it must return or change |
| Parameters | Names from the test's cast, not numbers: `X` the victim's private page, `VP` all the victim's private pages, `T` the victim's team, `PUB` a public page, `TP` a team page, `OX` the outsider's page, `NEW`, `GRP`, `GO`, `FOLD` nodes made during the run. The cast is picked from the `people` fixture by the test |
| Order matters | The list is one story: later statements depend on grants made by earlier ones |
| Seed | None: every statement is hand-written |
| Checksum | `CHECKSUM`: per set, the two counts and the SHA-256 of the file |
| Load | `$FIXTURE load hostile "$PWD/test.py" set=a9`. It loads nothing; it reads the test's source and fails unless the test tries exactly this list |
| Needs | The `people` fixture (version 2) at 10,000 people or more, loaded first |
| Used by | A9, A9b. Planned: B9, G2 |

What stays in the spikes: running the statements. Each test still holds its statements inline and runs them itself; the fixture is the same list as data (made from the source by `../cases.py`), and the load step refuses to start the spike if the two differ. A changed, added or removed statement is a new version of this fixture.

Not in the lists: A9b's twelve checks on the owner-rights functions, and the five statements of its part 2 that replay A9's findings 1 and 2. They are checks of that spike's own design, not statements any walled database must refuse.
