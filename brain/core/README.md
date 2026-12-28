# The Brain's core

The core keeps records and decides who may see or change them; packages say what kinds of record there are, and the core does not know them.
Three words carry everything: a record (node), a link between two records, a fact (what was written, by whom, when).
Knowledge (records, links, facts) is kept with no end; the Brain's own work (runs, the queue, counters) lies apart and ends by its term.

- [`sql/`](sql/README.md): the database. It decides access. Read sql/README.md, then sql/order: the files in the order they load.
- [`api/`](api/README.md): the process around it: HTTP, MCP and the worker. Read api/README.md: its tree goes from the ground up.
- [`tests/`](tests/): the tests of both, run by `../shared/checks/check`; the stand-ins for the outside (doubles.py) and stand-up.sh are here.

Begin here: api/README.md «Where to look», then sql/access/README.md. A new base: sql/create-database.sh. An older base carried into a new one: sql/carry.
Contracts with the outside: [`../shared/contracts/`](../shared/contracts/).
