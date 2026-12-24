# The state core

- [`sql/`](sql/): the data layer, one topic per file, loaded in file-name order by `install.sh <db>`.
- [`api/`](api/): brain-api over it: HTTP, MCP and the worker.
- [`tests/`](tests/): the tests of both, run by `../shared/checks/check`.
- `state.sql`: the whole schema in one file, generated from `sql/` by `build-schema.sh`; do not edit it.
- `bootstrap.sql`: the first records of a new brain.
- `flow.md`: one flow in a browser, step by step.

Its contracts are in [`../shared/contracts/`](../shared/contracts/).
