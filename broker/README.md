# credential-broker — the Connections credential broker (Python)

> One broker, used by the brain and by meetings. `VEXA_CONNECTIONS_ROUTES` names what an instance serves: `brain`, the
> brain's connections (and bot accounts too, when it is given their key), `bots`, bot accounts alone, or `own`, the
> connections, Git and mail of a deployment whose own service signs the calls. A deployment runs one instance for both or one for each, every instance with its own state and keys. The folder is self-contained: its
> image is made from this directory alone.

## Purpose

Keeps the keys people connect, and the saved sign-ins of meeting bots, and uses a key for its person without giving it back:
the caller gets the answer of a service, never the key. The exceptions are the bots' door, which returns a bot account's
profile to meeting-api, and with `own` the Git and mail hand-outs, each for one role. Decision record: [ADR-0040](../shared/docs/adr/0040-connections-credential-broker-is-a-product-service.md).

It is a service of its own because its force is trust isolation: whatever runs automations, agents or meetings must not be able
to read what is kept here.

## Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| consumes | brain-api (`brain/core/api/connections/broker.py`) | `credential-broker.v1`, role `human` | connections started, listed, disconnected, deleted |
| consumes | brain-api and the worker | `broker.v1`, signed with the core's key | a call of a Connection under a person's Grant: the answer only |
| consumes | the brain-api that runs in production until this core takes its place; the core of this repository never | `credential-broker.v1`, role `sensors`, and `human` for a person's leave | the changes of a calendar a person gave leave for, the list and events of their hooks |
| consumes | a service that keeps keys here | `held-connections.v1`, signed; a launched program's ticket | the kept key, to the service or program it belongs to |
| consumes | another service, through the brain's edge | `POST /hooks/{hook}`, signed with that hook's secret | an event |
| consumes | meeting-api (`bots/bot_accounts/`) | `credential-broker.v1`, role `bots` | bot accounts (ADR-0049): list by owner, get, put, state, delete, and the default per platform; a person's own LiveKit server: save, read without its secret, delete, and a listener's token for one room signed with it, all but delete switched off unless `VEXA_CONNECTIONS_LIVEKIT_SERVERS=on` |
| consumes | a deployment's own service (`own` only) | `credential-broker.v1`, roles `agent`, `human`, `git`, `sensors` | a person's connections, made and used; Git credentials and the mail password, handed to one role each ([who may call](vexa_broker/own_caller/README.md#who-may-call)) |
| calls | reviewed services | https to the hosts of the lists in `vexa_broker/outside/`; a person's own service at public addresses | a call with the key it is for |
| calls | a runner of end-to-end test accounts, where the cluster has one | `e2e-runner.v1`: an object each way in one namespace | an ask for a test account, and its key |
| writes | the brain's core | its API, as the broker's own identity | facts: connected, ended, an event |
| stores | its state volume, or an operator's OpenBao | `vexa_broker/store/` | encrypted versions |

Which of these an instance answers is `VEXA_CONNECTIONS_ROUTES`; with `bots` only the bots' row exists, with `own` that row and the own service's.
A call of a route that only `own` has is told so (`reason: route_not_served`). Network policies of
both charts, and a network of its own in Compose, admit only the callers above.

Two probes answer without a signature: `GET /health` is liveness (the process answers; it stays ok while the store is down,
since a restart does not bring a store back) and `GET /ready` is readiness (503 `unavailable` while the store does not answer).

What the callers' keys do and do not allow:

- The `agent` role is bound to a person by a signed identity the broker verifies with a public key. A caller with that role's
  key alone acts for nobody. The brain gives the broker this key and calls nothing with it.
- The `git` key, and with `own` the `sensors` key, hand out a secret: [who may call](vexa_broker/own_caller/README.md#who-may-call).
- The `human` role's key belongs to whoever resolves the person from their sign-in: brain-api. The broker trusts it for that.
- The `bots` role is bound to no person: whoever holds its key (`VEXA_CONNECTIONS_BOTS_KEY_FILE`) may read every bot account's
  profile, and meeting-api decides who may use which account. The key opens `/api/internal/bot-account` and
  `/api/internal/default-credential` and `/api/internal/livekit-server` (switched off unless `VEXA_CONNECTIONS_LIVEKIT_SERVERS=on`; until then it takes delete alone), and nothing else, through a door of their own ([`vexa_broker/bots`](vexa_broker/bots/README.md)).
  Without the key these routes do not exist.

The inside, folder by folder: [`vexa_broker/README.md`](vexa_broker/README.md). Beside it, `Dockerfile` makes the image, `pyproject.toml` says which Python packages it needs and how its tests
are run, `guard.v1.json` holds the settings of the
request guard that may stand in front (its limits and bans are off here), and `uv.lock` every Python package by version and hash, so
that each install gets the same ones. The flows, the two stores and the rules this
service meets: [`shared/docs/docs/connections.mdx`](../shared/docs/docs/connections.mdx).

## A gateway inside the deployment

A person's own service is reached at public addresses only. When the deployment's gateway has no public address, the operator
names it in `VEXA_CONNECTIONS_INTERNAL_GATEWAY` (chart: `broker.internalGateway`), as `http(s)://<name>[:<port>]`. A connection
whose host is exactly that name is then called there: GET only, no redirect, no proxy, pinned to an address that was checked, and
only while the name resolves to private addresses alone. Loopback, link-local and metadata addresses stay refused, and every other
host stays public. Over plain `http` the person's key crosses the deployment's own network unencrypted.

## Changing what may be called without a new image

Which services may be called, and how, ships in the image. A deployment can add to it with a signed list, named in
`VEXA_CONNECTIONS_OUTSIDE_LIST` (a public `https` address, or a folder; chart: `broker.outsideList`). Its public key is the image's, or
your own in `VEXA_CONNECTIONS_OUTSIDE_LIST_KEY_FILE` (chart: `broker.outsideListKeyConfigMap`). The released image holds no key, so name
yours. The broker reads the list at start and every minute. It takes one only when the signature is right, all of it fits, its number is
higher and it keeps all that the image allows; otherwise the last good one goes on, after a restart too. `outside_list_taken` and
`outside_list_kept` in the log say which.

```bash
python -m vexa_broker.outside.sign draft 1 > list.json              # what the image says; add to it, raise `revision` each time
python -m vexa_broker.outside.sign sign list.json private.pem out   # out/1.json, out/1.sig and out/current: copy `current` last
```

- **A list counts for a day.** Sign it again under the next number before that. An ended one is not taken from the source. The one
  that runs goes on, and `/ready` says `stale`: nobody loses a connection because a signer stood still.
- **To go back**, sign the older content under a higher number; to run the image's lists, a list with `"off": true` in place of the
  three documents. Unsetting the settings does the same at a restart.
- **A list only adds.** It cannot take away or change what the image allows; that needs a new image. After an upgrade a kept list that
  lacks something the new image allows is left, and the image's lists run until a newer one comes: draft it from the new image.
- **It is no emergency stop for a person's own key.** Domains it refuses are checked when a person connects a key, not at each call:
  disconnect such a key too. A Connection or an OAuth provider that leaves the list stops at its next use; revoke the provider's token
  at the provider, since the broker no longer calls it.
- **Whoever holds the private key**, or may change the public key the broker reads, decides where keys may be sent. Keep the first off
  the cluster.
- **What ran last is in the broker's store.** While the store does not answer, a broker with a list does not start. With an empty store,
  or another key, any list that has not ended is new to it.

## Contracts

**Owns:** [`broker/contracts/credential-broker.v1`](contracts/credential-broker.v1) — the
signed role assertion and every route's body. `vexa_broker/door/assertion.py` is the
contract's canonical signer, vendored byte-for-byte (`gate:fact-parity`).
**Consumes:** [`meetings/shared/contracts/gateway-identity.v1`](../meetings/shared/contracts/gateway-identity.v1)
— the gateway's signed identity; `vexa_broker/door/identity_token.py` verifies this form and the brain's own.
**Config:** `vexa_broker/config.v1.json` (`gate:config-contract`; compose and helm).

## Isolated evaluation

```bash
uv run pytest -q
```

`tests/` drives the whole broker through its app, offline: who may ask (forged, expired, replayed, mis-bound, wrong role), every
route against its contract, both stores, each kind of call, hooks, kept keys, bot accounts, and a boot from a real environment
that asserts a canary secret appears in no file and no log line.

## Status

- Image: `vexaai/vexa-credential-broker`, for meetings and for a brain alike.
- ✅ delivered — local AES-256-GCM store (default) and OpenBao KV v2 store (optional)
- ✅ delivered — Gmail, Google Calendar, declared Connections, a person's own key or OAuth app
- ✅ delivered — the routes of a deployment's own service (`own`)
- ✅ delivered — bot accounts (role `bots`, ADR-0049), called by meeting-api
- ✅ delivered — retention: a write keeps the current version and the one before it; delete destroys
  every stored version of a connection's credential and OAuth application, disconnect destroys the
  credential (the application stays, for reconnecting). Backups the deployment took keep what they hold.
- ✅ delivered — each connection record is sealed to its owner inside the encrypted value, and every
  read checks it
- ⬜ planned — more than one replica (state is SQLite on one volume; the chart pins `replicas: 1`)
