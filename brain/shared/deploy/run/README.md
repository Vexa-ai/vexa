# run

What the image can do, a program for each thing. All but `restore` run inside it.

- **Concern:** each thing that is done to a **Brain** as a whole: made, started, filled, looked at, brought back.
- **Without it:** compose and the chart would each know for themselves how a database is made and what «well» means, and sooner or later say two things.
- **With the others:** compose, the chart and the [proofs](../proofs/README.md) start them. They start the API, [core/sql/create](../../../core/sql/create/README.md), the [installer](../../../installer/README.md) and
  [core/move](../../../core/move/README.md), and decide nothing that these decide.
- **Tried alone:** `start`, `new-keys`, `verify` and `restore` by [imagecheck.sh](../proofs/imagecheck.sh), on a database that is thrown away. `verify` reads the examples of the contract
  [database](../../contracts/database/README.md) too, in [tests/](tests/test_verify.py). `first-packages` by [load](../../load/README.md), and `carry` with `core/move`.

| File | What it does |
|---|---|
| [start](start) | has the database made or taken through its next steps, and runs the API. Read it with care, and [to_this_version.py](../../../core/sql/create/to_this_version.py), which it asks |
| [new-keys](new-keys) | makes the keys of a new **Brain**, and shows them to nobody |
| [first-packages](first-packages) | puts in the first **Packages**, and later versions of them |
| [verify](verify) | is all well |
| [restore](restore) | does the copy come up. It runs on the machine itself, and starts the image beside a database of its own |
| [carry](carry) | moves what a **Brain** of version 1.6 holds into a new database, or only counts what would not fit. It goes when the last one is moved |

How each is called, and its settings, stand in [deploy](../README.md#doors).
