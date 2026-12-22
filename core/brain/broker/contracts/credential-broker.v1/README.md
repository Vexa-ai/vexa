# credential-broker.v1 — the Connections broker wire

The contract between the credential broker (`core/agent/services/credential-broker`) and its four
callers: agent-api's Connections routes (role `agent`), agent-api's Git credential store (role
`git`), the terminal's server-side Connections routes (role `human`), and meeting-api's bot-account
store (role `bots`, ADR-0049).

> **SEALED** — pinned in `contracts.seal.json`; changes ride the human `lane:contract` review
> (`pnpm seal:contracts` re-pins the hash).

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

> **Two copies of this contract id exist in the repository.** `core/agent/contracts/credential-broker.v1` is the one the
> repository's own seal pins, and the one agent-api, the terminal and meeting-api are built against. This copy is the wire of the
> broker under `core/brain/broker`, which is a later revision of the same service (it adds the hook routes, the sensor grants and
> the connections erase route) and is pinned by `core/brain/broker.seal.json`. They keep one id because both are `credential-broker.v1`
> on the wire: the callers' role names, the assertion format and the routes they share are the same, and the id is bound into
> every stored credential's encryption (`store.py`), so renaming this copy would make stored credentials unreadable. Until the two
> services are one, a change to a shared route is made in both copies.

## Surface

| File | What it is |
|---|---|
| `credential-broker.schema.json` | `$defs` for the signed assertion and every request and response body, plus `x-routes`: each route's method, path, the roles allowed to call it, and its body shapes |
| `assertion.py` | the canonical Python signer and verifier, stdlib only. Vendored verbatim into agent-api (`control_plane/broker_assertion.py`), the broker (`credential_broker/assertion.py`) and meeting-api (`meeting_api/bot_accounts/broker_assertion.py`); `gate:fact-parity` fails on a differing byte |
| `golden/` | one vector per shape and case; `SignedAssertionVector.*` are deterministic signing vectors both language bindings must reproduce |
| `validate.mjs` | `gate:schema`: goldens ≡ schema, routes resolve, and the signing vectors re-derive with `node:crypto` |

The TypeScript binding is `clients/terminal/src/app/api/connections/assertion.ts`. It is tested
against the same `SignedAssertionVector` goldens, so the two languages are held to one wire by
three derivations: Python, TypeScript and this validator.

## The assertion

Every request except the probes and a sender's `POST /hooks/{hook_id}` carries one header:

```
X-Vexa-Assertion: <base64url(claims JSON), unpadded>.<hex HMAC-SHA256(role key, encoded part)>
```

The claims bind role, actor, session, time, a single-use nonce, the method, the exact path with
its query, and the SHA-256 of the exact body bytes. The broker accepts an assertion from 30
seconds before to 5 seconds after its own clock, once. Each role has its own key, so a process
holding the agent key cannot perform a human-only operation.

An **agent-role** or **git-role** request also carries the gateway's signed identity for the person
it acts for, forwarded by agent-api exactly as the gateway sent it:

```
X-Vexa-Identity: <gateway-identity.v1 token>
```

The broker verifies it with the gateway's Ed25519 **public** key (`VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE`)
and requires its subject (`sub`) to equal the assertion's `actor`. Missing, invalid, expired, or
signed for anybody else → **401**, the same refusal as a bad assertion. Only the gateway holds the
private key, so holding the agent or git key is not enough to act for a person: agent-api can use a
person's connections and Git credentials only while it is serving a request the gateway signed for
that person. The `human` role carries no gateway signature: the terminal resolves the person from the
sign-in cookie against identity.

When that identity is a worker's, its `delegation.unit` names the agent session — the chat or
background job — the worker runs as. The assertion's `session` must then equal it (else **401**), and
it is what the broker writes to `audit.session` and logs as `session` (Vexa-ai/vexa#1783), so a
credential use joins to every log line that session caused. A person's own identity carries no unit
and the assertion's session is recorded as sent.

| Role | Held by | May |
|---|---|---|
| `agent` | agent-api, for the person in the forwarded `X-Vexa-Identity` | list, request, prepare, read mail and calendar, create and update Gmail drafts, create, update and cancel calendar events, read and narrow the person's connection-policy setting (`/api/preferences`), call a saved custom service, issue, list and revoke the person's sensor grants (`/api/sensor-grants`) |
| `human` | the terminal's server routes, for a signed-in person | everything `agent` may, plus store a credential, save an OAuth application, start and complete consent, disconnect, delete |
| `git` | agent-api's Git credential store, for the person in the forwarded `X-Vexa-Identity` | read and write that person's Git credentials (`pat/<person>`, `deploy/user-<person>.*`) and the deploy keys of the shared workspaces among the memberships signed with them (`deploy/ws-<id>.*`), nothing else |
| `sensors` | flows' sensor pool, for the person whose sensor it is (no `X-Vexa-Identity`; actor `<uid>`) | `POST /api/internal/sensor/calendar-changes` under a live sensor grant that person issued; `POST /api/internal/mail/smtp-credential` (actor `flows-mail`); read the events of the person's incoming webhooks (`/api/internal/sensor/hook-events`); it cannot create or revoke one. It cannot issue a grant |
| `bots` | meeting-api, for a bot (no `X-Vexa-Identity`; actor `user:<id>`, `company` or `meeting-api`) | `POST /api/internal/bot-account` only: list, read, save, re-state and delete saved signed-in browser profiles (bot accounts) |

## Bot accounts (role `bots`)

`POST /api/internal/bot-account` takes a `BotAccountRequest` and answers a `BotAccountResponse`
(`accounts`, plus `files` only for `get`). **list** returns the accounts whose owner is among
`owners`, metadata only. **get** returns one account and its profile files, 404 when absent.
**put** creates the account, or replaces the profile of an existing id; the stored owner and platform
must match the request's, else 409; the state becomes `ok` and `verified_at` now. **state** sets
`ok` or `signed_out` (`verified_at` now when `ok`). **delete** destroys every stored version and
the index entry, and is idempotent (200 with the deleted account, or `accounts: []`).

The broker keeps each account at `bot/<id>` (`{account, files}`, sealed with `account.owner`) and an
index `bot-index` (`{accounts: {id: BotAccount}}`), both written under its one lock; every action is
audited as `bot.account.<action>`. On a deployment without `VEXA_CONNECTIONS_BOTS_KEY_FILE` no
caller can use the route: a `bots` assertion is refused (401) and every other role is refused (403).

## Sensor grants (roles `agent`, `human`; read by `sensors`)

The sensors key is one key for the deployment, so it does not decide whose calendar is read: the
person does. `POST /api/sensor-grants` (`SensorGrantRequest` → `SensorGrant`) lets flows' sensors
read one ready `google_calendar` connection of the caller's, scope `calendar.read`, for at most 90
days; a new grant revokes the live one on that connection. Only the agent role, in a watched turn no
one else reads (the gateway's signature over the person), and the human role issue one; the sensors
role cannot. `GET /api/sensor-grants` lists the caller's grants; `POST
/api/sensor-grants/{grant_id}/revoke` ends one now (a narrowing, so an unwatched worker may too).

`/api/internal/sensor/calendar-changes` reads only under the owner's live grant on the connection
read; otherwise it answers 409 `sensor_grant_required` (none, revoked or expired) and audits the
read `refused`. Disconnecting or deleting the connection ends its grants. Once per state directory,
at upgrade, a calendar the broker's own audit shows a sensor read successfully in the last 14 days
gets a 30-day grant (`issued_via: upgrade`).

Each `CalendarChange` carries `links` and `video_url` (audit 43). `links` holds the https links that
have no credentials and whose host is a declared link host: either the host itself, or a host ending
in `.` plus that host. They come in candidate order (conference video entry point, `hangoutLink`,
location, description), with no duplicates and at most 20. The broker keeps no host list of its own.
It reads the hosts from the brain as its own identity: the operator's vouched installed record named
by `VEXA_CONNECTIONS_LINK_HOSTS_DECLARATION` (default `installed:platforms`, `declares.platforms`).
That record is cached for 5 minutes. If it cannot be read or names no host, `links` is `[]`.
`video_url` is the link the provider marks as the video, and otherwise the first entry of `links`.
The declaration only decides which links are recorded. It never decides where a key or a request goes.

## Incoming webhooks (roles `agent`, `human`; posted by senders; read by `sensors`)

A hook is a person's, like a connection. `POST /api/hooks` (`HookCreateRequest` →
`HookCreateResponse`; human, or agent in a watched turn no one else reads) makes one for the assertion's actor: an id `hk_` + 32 random hex, the `path`
a sender posts to (`/hooks/<hook_id>` on the brain's public host), and its signing secret, kept in the
credential store at `hooks/<hook_id>` sealed with the person. `stripe` needs the endpoint's `whsec_…`;
`vexa` takes one or gets a generated one, answered in that create only; a given secret is stored stripped. At most 20 live hooks per
person (409 above). The sensors role cannot create or revoke a hook. `POST /api/hooks/{hook_id}/revoke` (the hook's person only, else 404) destroys the
secret and every kept event.

`POST /hooks/{hook_id}` is the one route besides the probes with **no assertion**: the sender's
signature over the exact body is its credential (`HookScheme`: Stripe's `Stripe-Signature`, or
webhook.v1's `X-Webhook-Signature`/`X-Webhook-Timestamp`; a bare `Authorization: Bearer` is never
accepted; ±300 s). Any other method or path under `/hooks` needs an assertion (401). A verified event
is committed before the 200 `HookAccepted`, once per (hook, event id) (a redelivery writes nothing), kept 14 days, at most
10000 per hook and 64 MiB per person (the person's oldest first). Refusals are fixed sentences: 401 `Signature refused`, 404 `No such hook`, 400, 413
over 256 KiB (the broker's cap; brain-edge's own, 256,000 bytes, is lower). The broker makes no outbound call for hooks and holds no credential of the reader's.

The person's sensor reads them with `POST /api/internal/sensor/hook-events` (`HookEventsRequest` →
`HookEventsResponse`, role `sensors`, actor = `owner` else 403, the owner's own hooks only): up to 100 events after
`cursor`, fewer once they reach 512 KiB (`has_more`), and `pruned_after_cursor`, true when events of that hook after
`cursor` were pruned unread.

The same sensor lists the owner's live hooks with `POST /api/internal/sensor/hook-list` (`HookListRequest` →
`HookListResponse`, role `sensors`, actor = `owner` else 403): id, label, scheme and creation time, newest first. Never a
secret and never another actor's hook; a hook id is its URL, not its credential.
Like `hook-events`, the broker binds the call to a person only through the assertion's actor = `owner`; the person
binding is the brain core's, which forwards a sensor door only when the operator declared it, and always with `owner` :=
the authenticated caller (core/api/connections.py, role sensors). A holder of the raw sensors key could list any person's
hook ids (and so page their events), as it could already page the events of any hook id it knew.

## The connection policy on the wire

agent-api resolves the administrator's `_global/POLICIES.md` connection keys, narrows them by the
person's stored setting (`ActionPreferences`), and attaches the result to every read, draft and
calendar change as `policy` (`ActionPolicy`). The broker enforces it again: an agent-role call from a
worker without a person in the loop is served only when `policy.unattended` is true, and a calendar
id, attendee or recipient domain, notification or attachment outside it is refused with
`409 Refused by policy <key>: …`. Without `policy` the broker applies the safe defaults (no
background use, no attendee mail, the primary calendar only, no attachments).

`permission_required` names the missing permission (`drafts`, `calendar_write`); the human role asks
for one with `AuthorizeRequest.grant`. `ConnectionRow.permissions` lists what a grant carries.

## Probes and status codes

`GET /health` (liveness, `Health`) and `GET /ready` (readiness, `Readiness`) take no assertion.
`/health` stays `ok` while the credential store is down, since a restart does not bring a store back;
`/ready` answers 503 `unavailable` until the store answers again.

Every other non-2xx answer is an `Error` with a fixed sentence. **409** is a refusal the person can
act on (reconnect, grant a permission, fix the setup). **502** (an upstream answered unusably) and
**503** (an upstream cannot be reached or is rate-limiting) are faults to retry later, never a
request to reconnect. 401 is a missing or bad assertion or signed identity, 403 a role or credential
name this caller may not use, 422 a body that does not validate.

## Deliberately not in this contract

- **No route returns a stored credential to `agent` or `human`.** Only `git` reads a value back,
  and only for Git operations agent-api runs itself.
- **How the broker stores credentials** (an encrypted local store, or OpenBao) is a deployment
  choice behind a port, not part of the wire. See ADR-0040.
- **How the actor is resolved.** The assertion carries the subject its signer resolved. For the
  `agent` role the broker also checks it against the gateway's signature (above); the terminal
  resolves the `human` actor from the sign-in cookie, checked against identity on every request.
