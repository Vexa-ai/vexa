# tree

The checks that read the whole tree and need no service: who may import whom, what is written twice, what a machine must have.
`../gates.mjs` runs them; most can also be run alone, each file says how.

| File | What it holds |
|---|---|
| `import-graph.mjs` | TypeScript: which part may import which, by `../settings/.dependency-cruiser.cjs` |
| `isolation-py.mjs` | Python of `meetings/` and `brain/`: a package imports itself, what it declares, or an allowed edge; no circles; tests keep the same border |
| `domain-doors.mjs` | a call from one part to another goes through a door that is allowed; the brain and meetings meet only at the gateway |
| `parity.mjs` | a fact written in several places is the same in all of them (`../parity.json`) |
| `library_copies.py` | the shared library and the contracts' copies of the same rules say the same |
| `service-layouts.mjs` | no check: where a service keeps the file another check names |
| `vendor-payload.mjs` | the optional native meeting runtime stays out of what is shipped |
| `host-demands.mjs` | what an installation asks of the machine is listed in `../settings/host-demands.json` |
| `lock-files.mjs` | every package a lock file takes from a registry has its hash, and every install takes the lock's versions |
| `changed-files.mjs` | the changed files parse, and every Python name in them is defined |
| `docs-links.mjs` | reads the documentation tool's report of broken links; a link to a file of this repository on GitHub, at `main` or at a release tag, must name a path that exists |
| `calm.mjs`, `arch-dsl.mjs`, `arch-report.mjs`, `arch-viz.mjs` | the architecture model, its short form, the report and the picture made from it |
| `schema_digest.py` | the database the services declare, as one text to compare with the seal |

Not held by any check yet: the length of a file, its first lines, a README's sections and tree, failures that are swallowed,
history in comments, a stand-in for each neighbour of a service.
