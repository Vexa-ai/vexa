# The brain

The brain keeps what a group knows as records: a `node` is a record, a `link` ties two of them, a `fact` says what happened to one.
Who may see or change a record is decided in the database, so no service or package can go around it.

Meetings, people, deals and every other kind of record are packages. The core names none of them: a package is data that the
installer writes through the brain's own API.

## What is here

| Folder | What it is |
|---|---|
| [`core/`](core/) | The SQL core (`sql/`) and brain-api over it (`api/`): the HTTP calls under `/v1/`, the MCP tools at `/mcp`, and the worker that runs automations |
| [`../broker/`](../broker/) | The credential broker: it holds the keys a person or the deployment connects and answers with results, never with a key |
| [`installer/`](installer/) | `pkg`: reads a package, checks it, plans what it changes and writes that in one batch |
| [`packages/`](packages/) | Three example packages that turn an empty brain into one a person can use |
| [`edge/`](edge/) | The web server in front, as an image; its configuration is in the chart |
| [`shared/`](shared/) | What the parts share: contracts, the image and chart, the checks, and the stand the tests run on |

## Install it

**On one machine**, with Docker Compose: from a clone of this repository,

    brain/shared/deploy/compose/brain install you@example.com

starts PostgreSQL, brain-api and Edge, makes every secret on that machine and names you the first operator.
[`shared/deploy/compose/README.md`](shared/deploy/compose/README.md) says what it does, how to install the example packages, and how
to stop or remove it.

**On Kubernetes**, the chart is `shared/deploy/helm/charts/brain`. [`shared/deploy/README.md`](shared/deploy/README.md) says what an
install provides: a Postgres server, its two logins, the public key that callers' tokens are checked with, and the panel's address.
Then install the example packages as [`packages/README.md`](packages/README.md) shows.

The image is published on Docker Hub as `vexaai/vexa-brain:<commit>`, tagged by the commit of branch 1.0 it was made from (not every commit has one); the
compose install names the one it was tested with in `shared/deploy/compose/images.env`. To make one yourself, in `brain/`:

    docker build -f core/Dockerfile --build-arg BRAIN_BUILD=<label> -t brain:<label> .

The broker is made from `../broker` (`docker build -t brain-broker:<label> ../broker`); its published image is
`vexaai/vexa-credential-broker`, whose tags follow the meetings releases, not the Brain's commits.

Sign-in is off by default. To turn it on (`googleSignin.enabled`), the chart needs an https address (`api.panelOrigin`) and a Google
OAuth client with the redirect address `<api.panelOrigin>/api/auth/callback/google`, also when you add other
[providers](shared/deploy/signin/README.md). The broker needs sign-in on. Without sign-in the API and `/mcp` still answer a token
signed with the key pair the Brain was installed with (`./brain token` in the compose install).

## Check a change

    shared/checks/check            the seals, the contracts, the code and the unit tests; needs no Docker
    shared/checks/check release    and every test of `core/tests` on a throwaway Postgres 17, and the image starts

Run it here, in `brain/`. It prints one line for each part, `FAIL` for one that is red, and a change lands on the pass of
`check release`, on a host with Docker. [`shared/checks/README.md`](shared/checks/README.md) says how to run one part or one test. The installer's tests need no brain: [`installer/pkg/tests/README.md`](installer/pkg/tests/README.md).

Three things are sealed: `core/`, `../broker/` and `shared/contracts/`. A change to one of them also changes its seal, so it shows in
the diff. A change to `core/sql` is a schema step: a file in `core/sql/steps` and a line in its ledger, written by `core/sql/steps/new-step`.

## Known limits

- Writes to one record's usage limit go one at a time, and so do membership and filing links, one kind at a time.
- Putting a whole group inside another costs time that grows with the group.
- The database must commit durably (`synchronous_commit = on`); the core refuses a write that turns it off.
- A right to change a record can carry an end time. The right ends then, but what its holder shared or filed under it stays.
  Taking the right away by hand, before its time, ends that too; after its time, end those shares and filings yourself.
- Erasing yourself deletes a record only if nobody else can see or change it and it is in no collection that stays. Other records
  stay, and so do those that the brain or an automation keeps about you: your sign-in record with your email address, meetings and
  transcripts, calendar accounts.
- Whoever you let in to a record that stays keeps that access, and nobody else in the brain can end it, the operator included. So
  before you erase yourself, end the access you gave. Whoever should keep it is then let in again by someone who stays and may
  change the record: only once yours has ended, for while it stands giving it again changes nothing. After the erase only the
  owner of the database can end what you left.
- An erase can be refused, for example when a setup was landed on you or your automation wrote to records that stay. After one,
  usage counters can be off.
- Losing your right in a group does not revoke the webhooks you made for it. Revoke them then, or they go when you erase yourself.
- An upgrade that drops a usage limit leaves the old one. A right withdrawn from the account declaration stays on the accounts that
  have it: remove it there.
- `core/tests` has a test for most of these; `shared/checks/settings/red.json` lists the tests expected to fail.
