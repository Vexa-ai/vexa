# retention

How long a meeting is kept: erased past an age somebody set, and never while a legal hold covers it.

| File | What it holds |
|---|---|
| `hold.py` | what a deletion does first: asks whether a hold is in force, and refuses when it is or cannot be read |
| `policy.py` | which age applies to a meeting: its workspace's, its account's, the install's, or none |
| `sweep.py` | one pass: erases the meetings past their age, and finishes deletions that waited for a hold |
| `router.py` | the routes over holds and ages, and the answer of a refused deletion |
| `sql.py` | holds and ages over the tables, part of the transcript store |
| `fakes.py` | the same in memory, for tests |
| `tests/` | the tests of this folder |

A deletion of rows asks `assert_not_held` in its own transaction, under the row lock. A deletion of an object goes
through `HeldStorage`, which asks for each object and keeps a hold from being placed until that object is gone. What a hold covers is one
Postgres function in `vexa_shared/meeting_tables/legal_hold.py`; a trigger on `meetings` asks the same function, so a
held row stays whoever deletes it.

A new path that deletes something of a meeting does one of the two, and gets a case in `tests/test_hold_paths.py`.
