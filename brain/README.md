# The brain's state core

The state core of Vexa: three tables, an access model, and the services around them.

**Status: the data layer is promoted and tested (`core/`). The services are design and spikes. Nothing here is production code yet.**

## One command

    shared/checks/check

It brings up a fresh, resource-limited Postgres 16 container (the stand's), installs `core/sql`, loads the fixtures and verifies their checksums, runs every test in `core/tests`, prints one line per test and `PASS` or `FAIL`, exits non-zero on any failure, and writes `results/check.json`. Run it on a build host, from a checkout of this repository. It takes about 12 minutes (704 s on 20 Nov, half of it loading 10,000 people). `CHECK_ONLY="02 04" shared/checks/check` runs only those tests and is never reported as a pass.

## What is here

| Path | What | State |
|---|---|---|
| `core/sql/` | The data layer, one file per concern, loaded in order by `core/install.sh <db>` | Promoted from the spikes; each file says which spike proved it |
| `core/tests/` | One test per concern, run from fixtures by `shared/checks/check` | Last result below |
| `core/state.sql` | The whole schema in one file. Generated from `core/sql` by `core/build-schema.sh`; do not edit | The sum of what was promoted |
| `shared/stand/fixtures/core-company`, `shared/stand/fixtures/core-people` | Seeded data on the promoted schema, with recorded checksums | Used by `shared/checks/check` |
| `core/api/`, `core/seed/`, `core/flow.md` | The working version (20 Nov): brain-api v1 over `core/sql` with its MCP face at `/mcp` (generic tools + tools declared as data in setups), global and the operator's group as seeded data, the panel frame and templates as nodes, one flow in a browser | Dev stand only, with named stand-ins; see `core/api/README.md` |
| `core/api/server.py` class `W` and `web_route`, seed `web:routes` | **STAND ONLY — dev mock sign-in**: the lifted webapp pages unsandboxed on their own origin (127.0.0.1:18641, never /panel or /v1), an HttpOnly dev cookie, `/api/*` from the declared route map (G3): fixed answers and settings only, nothing runs (the account reads return with the billing build) | Signed-in page render blocked by the bundle's missing build env; see `docs/real-webapp.md` |
| `stand/` | The throwaway test stand: `shared/stand/stand.sh run <spike>` | See `stand/README.md` |

## What `core/` holds

Three tables hold all truth: `node`, `link`, `fact`. Four tables are derived and written only by the database: `closure` (from `member` and `in` links), `meter` (from usage facts), `cgrant` (the grants that sit on a collection) and `search_idx` (the audience-keyed search index). Every rule lives in the database. The application role can break none of them with plain SQL.

| Concern | File in `core/sql` | Proven by | Test in `core/tests` | Last result (20 Nov 2026 ~16:10Z, the build host) |
|---|---|---|---|---|
| Roles: owner, application, record | `01-roles.sql` | A6, A7, A9b | all | |
| The caller; time-ordered uuid ids | `02-ids.sql` | A6, A10 | `02_rules.py` | |
| Tables: node, link (three parts by kind), fact, closure | `03-tables.sql` | A1, A16, A10 | `00_fixtures.py` | PASS 9/9 |
| Closure kept exactly, two kinds, path counts | `04-closure.sql` | A2, A16 | `01_closure.py` | PASS 37/37 |
| The access check: `core_may_see`, `core_may_change`, `core_list` | `05-access.sql` | A1, A3, A9b, A10, A12, A16 | `04_access.py` | PASS 69/69 |
| Write rules | `06-rules.sql` | A6 and its extension, A16 | `02_rules.py` | PASS 147/147 |
| Change record | `07-record.sql` | A7 | `03_record.py` | PASS 39/39 |
| Walls (row-level security, forced) | `08-walls.sql` | A9, A9b part 2 | `04_access.py`, `08_hostile.py` | PASS 69/69 and 122/122 |
| Gate: usage against a limit, exact | `09-gate.sql` | A13 | `05_gate.py` | PASS 31/31 |
| Closure upkeep: compare and repair | `10-upkeep.sql` | A15 | `06_upkeep.py` | PASS 20/20 |
| `cgrant`: grants on collections, kept by triggers, with check/diff/repair; `core_list` follows collections through it | `11-cgrant.sql` (and `05-access.sql`) | A5 | `10_derived.py`, `04_access.py` | see below |
| Search: `search_idx(key, term, node)` keyed by where the grant sits, kept by triggers, check/diff/repair; `core_search(q, lim)` | `12-search.sql` | A8, A3 part 2 | `10_derived.py`, `11_search.py` | see below |
| Speed guard at 10,000 people | (all of the above together) | A1 | `07_speed.py` | PASS 21/21 (worst 1.38 times A1) |

How the application calls it: set the caller for the transaction with `SELECT set_config('core.caller', '<node id>', true)`, then plain SQL. Reads go through `core_may_see(id)`, lists through `core_list(before, lim)`, search through `core_search(q, lim)`, writes are plain `INSERT`, `UPDATE`, `DELETE`. `core/tests/shapes.py` holds the read and list statements.

## Two open questions

Each is marked by one `-- OPEN` comment in `core/sql`; its answer changes that one spot.

1. `06-rules.sql`: any holder of `change` may end another holder's `change`, the creator's included. Built as: allowed, except the node's last lasting one.
2. `03-tables.sql`: who the first admin of a new brain is. Built as: the install creates no node; the admin comes with the install.

## Known limits, accepted

- **Reads cost more behind the walls.** Up to 2.3 times on the cheapest reads (A9b, way (a)). The fixed part is about 0.2 to 0.35 ms a read.
- **One hot node at the gate takes one request at a time.** 7.45 ms typical with 64 callers on one node (A13). With durable writes the ceiling is the disk's; not measured.
- **`member` and `in` writes go one at a time per kind** (one lock each). Exact, not parallel (A2, A11).
- **Nesting a whole group costs the group's size**: about 0.3 to 0.4 s for 20,000 members (A2, A10).
- **A join needs two parties** and its real shape is not built. Fixtures and tests use a stand-in (a short loan of `change`), which must not become the design (A16).
- **Everything here stacks.** A link write passes the rules, the closure trigger, the record (two facts) and the walls. The spikes measured each alone; together a `member` add is about 0.7 ms here against 0.27 to 0.43 ms alone.
- **No durable-write number.** The stand runs with `synchronous_commit` off.

## Not promoted, and why

| What | Why |
|---|---|
| Walk | A12 failed its sparse case; the search index serves it (A8 once, A3 part 2 again), but the walk itself is built later |
| Finer membership locks | A11: keep one lock per kind |
| The API, events, the clock, bytes, the four doors, sensors | Stage B |
| Bootstrap (the first admin, "all") | An open question (above) |

## How the work is organised

1. **The stand:** one command brings up a database, runs every test, cleans up.
2. **The data:** spikes on the three-table layout; what they prove is promoted into `core/` with its test. *(this is where we are)*
3. **The services:** the API and caller check, the rule evaluator, the clock, events and the work queue, bytes, the four doors, audit.
4. **The whole core:** everything running together, tested only through the API.
5. **Seal:** a versioned API contract and an independent review.

Global setup is built only after step 5.
