# The state core

- [`sql/`](sql/README.md): the database, one folder per topic; `sql/create-database.sh` makes a new one.
- [`api/`](api/): brain-api over it: HTTP, MCP and the worker.
- [`tests/`](tests/): the tests of both, run by `../shared/checks/check`.
- `flow.md`: one flow in a browser, step by step.

Its contracts are in [`../shared/contracts/`](../shared/contracts/).
