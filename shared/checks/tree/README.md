# tree

The checks that read the whole tree and need no service: who may import whom, what is written twice, what a machine must have.
`../gates.mjs` and [`../parts`](../parts) run them; most can also be run alone, each file says how.

| File | What it holds |
|---|---|
| `import-graph.mjs` | TypeScript: which part may import which, by `../settings/.dependency-cruiser.cjs` |
| `isolation-py.mjs` | Python of `meetings/` and `brain/`: a package imports itself, what it declares, or an allowed edge; no circles; tests keep the same border |
| `domain-doors.mjs` | a call from one part to another goes through a door that is allowed; the brain and meetings meet only at the gateway |
| `parity.mjs` | a fact written in several places is the same in all of them (`../parity.json`) |
| `library_copies.py` | the shared library and the contracts' copies of the same rules say the same |
| `vendor-payload.mjs` | no native library is kept in the tree, and nothing of ours builds or loads one |
| `host-demands.mjs` | what an installation asks of the machine is listed in `../settings/host-demands.json` |
| `lock-files.mjs` | every package a lock file takes from a registry has its hash, and every install takes the lock's versions |
| `changed-files.mjs` | the changed files that are not Python parse, and hold no mark of an unfinished merge |
| `names_there.py` | in the whole tree: Python parses, every name of it is defined, and every name taken from a module of ours is there, by programs with no ending, settings and shell scripts too |
| `docs-links.mjs` | reads the documentation tool's report of broken links; a link to a file of this repository on GitHub, at `main` or at a release tag, must name a path that exists |
| `reading.py` | a file says at its top what it is for, and why it is long; no swallowed error, number without a reason, plan, person, price or history in the code; a link between tables is held by the database |
| `two_places.py` | no stream, table, outside address or side of a contract is written from two places, and no twelve lines stand in two, unless the README of one says why |
| `left_over.py` | no function or column that nobody names, no file that no README names, no README that names a file that is gone |
| `doors.py` | Python: no circle of files, nothing private taken from another folder, no Package that is not under `uses`, no test that asks outside |
| `sources.py` | no check: which files are ours, and how those five tell a fault. With `--since` only what is more than at that commit is red, so there is no list of what is allowed |
| `calm.mjs`, `arch-dsl.mjs`, `arch-report.mjs`, `arch-viz.mjs` | the architecture model, its short form, the report and the picture made from it |
| `schema_digest.py` | the database the services declare, as one text to compare with the seal |

Not held by any check: a README's sections and tree, whether a first line or a reason is true, a stand-in for each neighbour of a service.
