# tests

What the core promises, one file for each promise. A test is named for what must hold.

The folders are named as the folders they check, so the test of a thing is where you look for it. The page of a folder lists its promises.

```
tests/
  README.md     this page
  loading/      the files make a brain, move an older one, and say truly what the API may do
  access/       who may see and change what
  records/      what a record remembers
  reading/      the answer is right and complete
  packages/     a release becomes what is in force
  work/         work is done once, within its bounds
  speed/        it stays fast when it is large
  api/          the API's own code, one folder for each folder of core/api
  runner/       runs them on the stand and merges the results; `runner/tests` lists what needs a database
  *.py          tests of the API's own code and the helpers the tests share, listed below
```

Tests in this folder that run the API's own code against a database:

- `17_account_link.py`: a signed-in person reaches the one account record about them; none or two reach nothing.
- `18_whoami_space.py`: whoami's space and count's other ends answer as plain statements do, and stay fast for a holder of 10,000 grants.
- `55_find.py`: find, walk and search: order, cursor, sight, sorting and ceilings, the search index under races and before it is filled.
- `57_get_pieces.py`: get's pieces stay within the asked bytes, read on whole, and its key ids equal the core's.
- `73_owned_by.py`: find and search say which Type owns each result's kind, and only a Type the caller may see.
- `73_read_path.py`: a caller's erase receipt and end are read in one statement, and JIT is off for each API transaction.
- `86_parallel_reads.py`: a read tool's steps run at once, each under the request's bound, and answer in order.
- `90_find_body.py`: how find cuts a result's body and says what it left out; `fields` and `body_bytes`.
- `90_tally.py`: tally counts only what find answers: time buckets, splits, sums, groups and their limits.
- `91_tool_own.py`: a declared tool ends, unends and edits only the caller's own node that it keyed.
- `92_tool_repress_link.py`: a tool pressed again after a revoke keeps its existing `in` link instead of failing.
- `93_tool_door.py`: `POST /v1/tool` runs a declared tool as the signed-in person, with the same answer as MCP, and refuses the rest.
- `94_shared_tools.py`: a tool that gives rights is shared by no write, and a filing does not read what lies beside it.
- `95_operator_records.py`: a group's own tool may change what a member of the operator's group wrote, of a kind its own package declares, and point at the rest.

Tests of the API's own code alone, with no database:

- `unit_codegate_test.py`: the code gate allows its one use of `signal` and refuses every other.
- the op and condition tests are in `api/language/`, the worker's in `api/runs/`.

A static check, with no database:

- `done_static.py`: the core names no package, and no core module grows past its line limit; `done_static.json` holds its lists.

Helpers:

- `lib.py`: what the tests share: a fresh database, people, and acting as one of them.
- `lc.py`: the same for a record's and a person's life in a brain, up to the erase.
- `kind_node.py`: one node with 40,000 facts, a few of a rare kind.
- `land_reads.py`: a setup of kinds, and how often landing them reads the node table whole.
- `api_text.py`: the API's source by folder, for a test that runs the very statement the API runs.
- `client.py`: a small HTTP client for the API, shared by its tests and by the script that fills a stand.
- `shapes.py`: the statements of a gated read and a gated list.

Every test acts the way the product does: as the application's login, with a person as the caller. The owner is used only to prepare a case and
to compare. Each test makes a database of its own.

A mistake that was found once becomes one more case in the test of the promise it broke.
