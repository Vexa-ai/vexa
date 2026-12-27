# sql.v1 · what core_app may call and read

The API logs in as `core_app`. This contract lists every function, table and sequence of schema public on which `core_app` has a
privilege, as core/sql writes them. Its one other grant, SELECT on the migration tool's own table in schema brain_deploy, is the
deploy tool's bookkeeping and is left out. Nothing else in schema public is the API's to call.

| File | What is in it |
|---|---|
| `sql.schema.json` | `x-functions`, `x-tables`, `x-sequences`: the list; `$defs`: the shape of one entry |
| `golden/accept-*.json`, `golden/refuse-*.json` | entries that must validate and entries that must not, checked by `shared/checks/gates/contractgoldens` |

## One function

`"<name>(<argument types>)": {returns, caller, refuses, writes, sql}`

- `returns`: the result type, as schema.seal.json records it.
- `caller`: `worker` when the body, or `core_run_worker` which it calls, refuses a caller who is not the worker; `operator` when the body refuses a caller who is not the operator; else `any`.
- `refuses`: the SQLSTATEs the function's own `RAISE EXCEPTION` lines name (`P0001` when a line names none). A refusal from a
  trigger the function sets off is on the table it writes, under `x-tables`.
- `writes`: the node, link and fact statements in its body.
- `sql`: the file under core/sql with its live body (the last `CREATE FUNCTION` of that name and argument types).

These lines are read in a function's own body, by a program. What a caller meets can be more: a function it calls refuses, a trigger writes.
`core/sql/api_may.json` says that, with an example of every call, and `core/tests/loading/api_may.py` checks that it never says less than this.

## One table

`{read, insert, update, delete, rls}`, and for node, link and fact `refuses`: per statement, the SQLSTATEs of each trigger that fires
on it and of the functions they call.

## How it is checked

`shared/checks/gates/contractcode`, offline, both ways: the list equals the `core_app` privileges of schema public in schema.seal.json; each
live body hashes to the body schema.seal.json records; each field equals what the body says. schema.seal.json is itself checked
against a fresh database by `shared/deploy/proofs/imagecheck.sh` (`seal check-schema`). The goldens fix the shape of one
entry; which entries the list has is checked against the code.
