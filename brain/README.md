# The brain

The brain keeps what a group knows as records: a `node` is a record, a `link` ties two of them, a `fact` says what happened to one.
Who may see or change a record is decided in the database, so no service or package can go around it.

Meetings, people, deals and every other kind of record are packages. The core names none of them: a package is data that the
installer writes through the brain's own API.

## What is here

| Folder | What it is |
|---|---|
| [`core/`](core/) | The SQL core (`sql/`) and brain-api over it (`api/`): the HTTP calls under `/v1/`, the MCP tools at `/mcp`, and the worker that runs automations |
| [`broker/`](broker/) | The credential broker: it holds the keys a person or the deployment connects and answers with results, never with a key |
| [`installer/`](installer/) | `pkg`: reads a package, checks it, plans what it changes and writes that in one batch |
| [`packages/`](packages/) | Three example packages that turn an empty brain into one a person can use |
| [`edge/`](edge/) | The web server in front, as an image; its configuration is in the chart |
| [`shared/`](shared/) | What the parts share: contracts, the image and chart, the checks, and the stand the tests run on |

## Install it

The image is `shared/deploy/Dockerfile` and the chart `shared/deploy/helm/charts/brain`. [`shared/deploy/README.md`](shared/deploy/README.md)
says what an install provides: a Postgres server, its two logins, the public key that callers' tokens are checked with, and the
panel's address. Then install the example packages as [`packages/README.md`](packages/README.md) shows.

## Check a change

    shared/checks/check

Run it here, in `brain/`, on a host with Docker. It checks the seals first, then the contracts, the code and the unit tests, and
prints a `FAIL` line for each that is red. If none is, it starts a throwaway Postgres 17, installs `core/sql`, loads the
fixtures, runs every test of `core/tests` and starts the image. `CHECK_ONLY="02 04" shared/checks/check` runs only those tests and
never counts as a pass. The installer's tests need no brain: [`installer/pkg/tests/README.md`](installer/pkg/tests/README.md).

Three things are sealed: `core/`, `broker/` and `shared/contracts/`. A change to one of them also changes its seal, so it shows in
the diff. A change to `core/sql` is a schema step: a file in `shared/deploy/migrations` and the next number in `shared/deploy/SCHEMA_SEQ`.

## Known limits

- Writes to one record's usage limit go one at a time, and so do membership and filing links, one kind at a time.
- Putting a whole group inside another costs time that grows with the group.
- The database must commit durably (`synchronous_commit = on`); the core refuses a write that turns it off.
