# credential-broker — the Connections credential broker (Python)

## Purpose

Holds the third-party credentials a person connects — a Gmail or Google Calendar authorization, an
API key or OAuth application for a custom service, a saved Git token — and uses them on that
person's behalf without returning them. A caller receives results (mail, events, a service response,
a bot's saved sign-in), never a stored credential it has no role for. Decision record:
[ADR-0040](../../shared/docs/adr/0040-connections-credential-broker-is-a-product-service.md).

In this tree one service calls it: meeting-api, for saved bot accounts. The `agent`, `human`, `git`,
`sensors` and `signals` roles are part of the contract and have no caller here; a deployment that
brings its own assistant, panel or flows engine signs with their keys.

A separate service rather than a meeting-api module (P10) because its force is trust isolation: the
human key — the authority to consent and store — must live in no process an automated caller can
reach.

## Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| consumes | a client on a person's behalf | `credential-broker.v1`, role `agent`, plus the gateway's `X-Vexa-Identity` for the same person (`gateway-identity.v1`) | request, prepare, list, read, draft, call — results only |
| consumes | a Git client on a person's behalf | `credential-broker.v1`, role `git`, plus the gateway's `X-Vexa-Identity` for the same person | the person's Git token and deploy keys, and the deploy keys of shared workspaces signed as theirs |
| consumes | a server that signed the person in | `credential-broker.v1`, role `human` | consent, credential save, disconnect, delete |
| consumes | meeting-api (`vexa_meeting_api/bots/bot_accounts/`) | `credential-broker.v1`, role `bots` (no `X-Vexa-Identity`; meeting-api acts for a bot) | bot accounts — saved signed-in browser profiles (ADR-0049): list by owner, get, put, state, delete; a person's own LiveKit server: save, read without its secret, delete, and a listener's token signed with it |
| calls | Google OAuth, Gmail, Calendar APIs | fixed URLs in `providers.py` | tokens, reads, drafts |
| calls | a human-approved HTTPS endpoint | `secret_service.py` (public addresses only, DNS pinned, no redirects) | one custom-service request |
| stores | its state volume, or an operator's OpenBao | `store.py` | encrypted credential versions |
| reads once | a retired `<workspaces>/.secrets/` directory (operator-run) | `import_git_legacy.py` | Git credentials older releases kept there, moved into `git/<name>` |

Who can open a connection to the broker: on Compose meeting-api alone, over a network nothing else
joins. On Helm, by its NetworkPolicy, meeting-api when bot accounts are on, and the Pods of a flows
engine you run when `flows.apiUrl` and `networkPolicy.flows.peers` name it; with neither, nothing.

Two probes answer without an assertion: `GET /health` is liveness (the process answers; it stays
ok while the store is down, since a restart does not bring a store back) and `GET /ready` is
readiness (503 `unavailable` while the credential store does not answer, logged as a `store`
fault).

The `agent` and `git` roles are bound to a person by the gateway rather than by the caller. Every call carries the gateway's signed identity for the person the request acts for,
forwarded unchanged; the broker verifies it with the gateway's public key
(`VEXA_GATEWAY_IDENTITY_PUBLIC_KEY_FILE`) and refuses the call unless it names the assertion's actor.
The git role then serves only that person's own names (`pat/<person>`, `deploy/user-<person>.*`)
and the deploy keys of shared workspaces among the memberships signed with them (`deploy/ws-<id>.*`).

What this does and does not stop:

- The agent and git keys alone act for nobody. A request needs a gateway signature the broker accepts.
- Their holder does see every signature a person's request carries. A signature lives 60 seconds as
  the gateway signs it; the broker accepts at most 300 seconds, plus 30 seconds of clock skew. A
  compromised holder can therefore act, through either role, for anyone whose request it served
  within that window, and for nobody else.
- A shared workspace's members are decided by its own `policy/members.json`, and
  the gateway signs admin-api's mirror of that list. For
  `deploy/ws-` keys the broker's check is therefore only as strong as that mirror, and a member the
  mirror has missed is refused.
- The human role's holder resolves the person itself, and the broker trusts its key for that.
- The bots role belongs to meeting-api and is bound to no person: whoever holds its key
  (`VEXA_CONNECTIONS_BOTS_KEY_FILE`) may read every bot account's profile, and meeting-api decides
  who may use which account. It reaches `/api/internal/bot-account` only. A deployment without the
  key has no bot accounts: the route refuses every caller.

## How it works and why it complies

The end-to-end flows, the two stores and how `VEXA_CONNECTIONS_STORE` selects one, the single-writer table,
the architecture rules this service meets and the deny tests that prove each protection are in
[`shared/docs/docs/connections.mdx`](../../shared/docs/docs/connections.mdx) under "How it works" and
"Why it complies".

## Contracts

**Owns:** [`meetings/shared/contracts/credential-broker.v1`](../shared/contracts/credential-broker.v1) — the
signed role assertion and every route's body. `src/credential_broker/assertion.py` is the
contract's canonical signer, vendored byte-for-byte (`gate:fact-parity`).
**Consumes:** [`meetings/shared/contracts/gateway-identity.v1`](../shared/contracts/gateway-identity.v1)
— the gateway's signed identity; `src/credential_broker/identity_token.py` is its verifier, vendored
byte-for-byte.
**Config:** `src/credential_broker/config.v1.json` (`gate:config-contract`; compose and helm).

## Isolated evaluation

```bash
uv run pytest -q
```

`tests/` covers the assertion boundary (forged, expired, replayed, mis-bound, wrong role), the
forwarded identity on the agent and git roles (missing, forged, expired, another person's, a
shared-workspace key outside the signed memberships), every
route against the contract in both directions (`test_contract_conformance.py`), the two store
adapters, the Google and custom-service adapters offline, the custom-service host confirmation, and a boot from a
real environment with the encrypted store, asserting a canary secret appears in no file and no log
line. `test_bot_accounts.py` covers the bots role: each action, owner-filtered listing, the
owner/platform pin on put (409), delete destroying every version, the other roles and an unconfigured
key refused, and store faults as 503.

## Status

- ✅ delivered — product service: image `vexaai/vexa-credential-broker`, compose service, helm
  Deployment + Service + PVC + Secret + NetworkPolicy (0.13.2)
- ✅ delivered — local AES-256-GCM store (default) and OpenBao KV v2 store (optional)
- ✅ delivered — Gmail, Google Calendar and custom-secret connections; Git credential store
- ✅ delivered — bot accounts (role `bots`, ADR-0049): the broker route and meeting-api's caller
  (`vexa_meeting_api/bots/bot_accounts/`)
- ✅ delivered — retention: a write keeps the current version and the one before it; delete destroys
  every stored version of a connection's credential and OAuth application, disconnect destroys the
  credential (the application stays, for reconnecting). Backups the deployment took keep what they hold.
- ✅ delivered — each connection record is sealed to its owner inside the encrypted value, and every
  read checks it; the agent role serves a caller only with a person in the loop (listing excepted)
- ⬜ planned — provider-side revocation on disconnect
- ⬜ planned — more than one replica (state is SQLite on one volume; the chart pins `replicas: 1`)
