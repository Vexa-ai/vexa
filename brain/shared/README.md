# shared

What the parts of the **Brain** have in common, and what is needed to build, install and check them.

- **Concern:** what belongs to no part alone, because several go by it.
- **Without it:** each part would have its own copy of what was promised, and its own road to the database.
- **With the others:** what runs for people takes from here its contracts, the road to the database and the programs that start it, and nothing else. Who leans on whom stands under [Doors](#doors).
- **Tried alone:** each folder by itself, and its page says how.

| Folder | What it answers |
|---|---|
| [contracts](contracts/README.md) | what the parts promised each other, with examples that both sides run |
| [postgres](postgres/README.md) | how a question goes to the database, and its answer comes back |
| [deploy](deploy/README.md) | how a **Brain** comes to run, on one machine or in a cluster, and how one goes back |
| [checks](checks/README.md) | is a change sound: one command |
| [stand](stand/README.md) | what stands in for the other parts in a test |
| [load](load/README.md) | how quick it is with many people, and whether two versions give the same answers |

Each folder and each file has one concern, and each rule stands once: [how it is written](../README.md#how-it-is-written).

## Doors

Who leans on whom. `LEANS` in `checks/places` says the same of `contracts`, `postgres`, `stand` and the parts beside this folder, and holds them to it:

| Folder | May lean on |
|---|---|
| `contracts`, `postgres` | nothing |
| `stand` | `contracts`, `postgres` |
| `checks`, `deploy`, `load` | everything |

`core/api` leans on `postgres`. `installer` reads the forms of `contracts`, and leans on `core/api/language` alone: it asks the core's own language before it sends anything.

Nothing that runs for a customer leans on `stand`, `checks` or `load`. The doors of each folder are in its own page.
