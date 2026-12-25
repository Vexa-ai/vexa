# identity.v1 — scoped token · access decision

The sealed identity contract. Two shapes, both derived from the real admin-api token model
(`libs/admin-models` + admin-api `/internal/validate`):

- **`ScopedToken`** — `subject` (owning user id), `scopes[]` (`bot|tx|browser`, mirrors admin-models
  `VALID_SCOPES`), `expires_at` (RFC3339 or `null` = non-expiring), optional `email` / `issued_at`.
  This is what `tokens.py` mints and validates.
- **`AccessDecision`** — the verdict `canAccess(subject, resource, action)` returns. **Default-deny**:
  `allow=false` unless a policy explicitly grants. `reason` is a stable code
  (`owner | not-owner | default-deny | missing-scope | token-expired`).
- **`ResourceKind`** — the three guarded read paths: `meeting_transcript`, `recording`, `ws_subscribe`.

## `/internal/validate` — the authz oracle

The gateway and flows resolve every bearer with `POST /internal/validate` on
the internal tier (`X-Internal-Secret` = `INTERNAL_API_SECRET`).

- **`ValidateRequest`** — `{"token": …}`: an API key, or a delegation token (`vxd_…`,
  [delegation.v1](../delegation.v1/README.md)). A delegation token is answered only beside
  `AcceptsDelegationHeader` (below).
- **`ValidateResponse`** — `user_id`, `scopes`, `max_concurrent`, `email`, `is_admin`, plus the
  owner's webhook (`webhook_url`, `webhook_secret`, `webhook_events`) and shared-workspace
  memberships (`workspaces`) when they exist. For a delegation token, `scopes` are exactly
  `["bot", "tx"]`, `is_admin` is always `false`, and two fields appear that an API key never has:
  `delegation` (`ValidateDelegation`: the dispatch's `regime`, `workspaces` ceiling and `target`, and the `unit` the token was minted for)
  and `person_is_admin` (whether the person it acts for is the instance admin). Its
  `workspaces` are the person's memberships narrowed to that ceiling (delegation.v1
  `ceiling_reads`; `"*"` keeps them all), because the services behind the gateway read them as the
  workspaces the bearer reads through. The gateway signs this answer onward as gateway-identity.v1
  claims.
- **`admin_account`** — is the bearer the deployment's dedicated **admin account**, the only identity
  that sets up the instance's flows (`meetings/identity/vexa_identity/signin/admin_account.py`: a row created as one
  while `VEXA_ADMIN_ACCOUNT` names its address, and still named)? Always stated for an API key, always
  `false` for a delegation token, whose `person_admin_account` asks it of the person instead. It is
  not `is_admin`: the instance admin is a person. The admin
  account's `max_concurrent` is always `0` — it launches no bot. A resolver reads a missing field as
  `false`, so an older identity fails closed.
- **`email_verified`** — was `email` proven by a sign-in: an emailed link the person redeemed, or an
  identity provider that vouched for the address (Google's `email_verified`, a pinned Microsoft
  tenant, a generic OIDC token that says `email_verified: true`)? Identity keeps the proof with the
  address it proves (admin-api `public_profile.record_email_verified`), so an account made with an API
  call, or one whose address changed since, is `false`. Always stated; a resolver that finds it
  missing reads `false`. For a delegation token it is the person's. Anything keyed by the address
  alone asks for `true`.
- **`key_id`** — the API key's row id (never the key), stated for an API key or a session and absent
  for a delegation token. A service that acts later on a request asks the internal
  `GET /internal/users/{user_id}/api-keys/{key_id}` (`PersonApiKey`, below) whether the key is still live.
- **`credential_class`** — always stated, positive evidence: `session` for a
  signed-in browser's key (admin-api `api_tokens.kind = 'session'`, minted only by
  `POST /internal/sessions`, which needs the internal secret AND `X-Terminal-Session-Secret`),
  `key` for every other API key (self-serve, admin-minted, legacy — a `browser` scope on a key proves
  nothing), `delegation` for a delegation token. A decision that must be a person's own act asks for
  `session`; a resolver that finds the field missing (an older identity) reads "not a session".
- **Failures** — `503` without an internal secret outside dev mode; `403` on a wrong one; `401`
  `Missing token` · `Invalid token` · `Token expired` · `Delegation tokens are not accepted on this
  deployment` · `Invalid delegation: <reason>` (delegation.v1 `RefusalReason`; `revoked` once the
  unit the token was minted for has ended) · `Invalid delegation: scope` (a verified token whose
  `scope` is not a delegation.v1 `Scope`) · `Invalid delegation: no such user`. A delegation token
  whose revocation cannot be checked (the store is unreachable) is `503 Delegation revocation store
  unavailable`, never an answer; an API key never reads that store.

### A delegation answer only to a caller that asks for one (`#/$defs/AcceptsDelegationHeader`)

A delegation token's 200 is a person's 200 plus `delegation` and `person_is_admin`. A resolver that does not
read those two fields would take the holder for the person and drop the ceiling. So a caller
declares that it reads them:

| | |
|---|---|
| **Header** | `X-Vexa-Internal-Accepts-Delegation: 1` (case-insensitive name; in the `x-vexa-internal-` family, which the gateway never forwards from a client) |
| **With it** | a `vxd_` token is verified and answered as above |
| **Without it** (or any value other than `1`) | a `vxd_` token is refused exactly like a bearer nobody answers to: `401 Invalid token` |
| **API keys** | answered the same either way |

Callers that send it: the gateway and flows-api.

**Minimum versions.** The declaration arrived in **v0.13.2**. A gateway older than v0.13.2 does not
send it, so a v0.13.2 identity refuses it every delegation token: delegated tool calls fail with 401
until the gateway is upgraded — closed, never open. Upgrade the gateway, the MCP, admin-api
and flows-api together.

## The internal GET routes (`#/$defs/InternalPaths`)

What the meeting API and the gateway's service door ask identity about a person, each with
`X-Internal-Secret` and read-only. `InternalPaths` names each route by the shape it answers:

| Shape | Route | Read by | For |
|---|---|---|---|
| `BotContext` | `/internal/users/{user_id}/bot-context` | meeting-api | every bot start: the cap and admission limits, the default bot name, the auto-join block list, the speech service and languages, the webhook, the receiver of each participant's live sound |
| `CalendarConfigs` | `/internal/calendar-configs` | meeting-api | the calendar sync: every connected calendar, a page at a time |
| `PersonEmail` | `/internal/users/{user_id}/email` | meeting-api, the service door | naming who a meeting is shared with |
| `PersonAdmin` | `/internal/users/{user_id}/is-admin` | meeting-api, the service door | who may manage the company's bot accounts |
| `PersonApiKey` | `/internal/users/{user_id}/api-keys/{key_id}` | meeting-api | a queued start: is the key that asked still live |
| `PersonMemberships` | `/internal/users/{user_id}/memberships` | meeting-api | a person's role in a workspace |
| `PersonIdentity` | `/internal/users/{user_id}/identity` | the service door | signing a call it makes for a person |

`BotContext` states its required fields always. A reader that finds one missing has not read this answer.

Both sides are held to the goldens: identity's routes answer them field for field
(`meetings/identity/tests/test_internal_answers_contract.py`), and the readers act on them
(`test_identity_answers_contract.py` in `meetings/meeting-api/tests/` and `meetings/gateway/tests/`).

## The operator's routes a sign-in client calls (`#/$defs/AdminPaths`)

The dashboard finds or makes the account of a person who signs in, mints the key its cookie carries, and
lists and revokes the person's keys, with `X-Admin-API-Key`. `AdminAccount`, `AdminAccountCreate`,
`AdminKeyMint`, `AdminKeyMinted` and `AdminKeys` are what goes each way. Held by
`meetings/identity/tests/test_admin_answers_contract.py` and
`meetings/clients/dashboard/tests/admin-api-contract.test.ts`.

## Goldens (`golden/`)
`<Shape>.<case>.json` — the prefix is the `$def` it must conform to.
- `ScopedToken.valid.json` — in-scope, far-future expiry.
- `ScopedToken.expired.json` — past `expires_at` (shape-valid; rejected at validation time, not by schema).
- `ScopedToken.scoped.json` — single-scope, non-expiring (`expires_at: null`).
- `AccessDecision.owner-allow.json` / `AccessDecision.not-owner-deny.json` — the allow/deny verdicts.
- `ValidateRequest.token.json` — the oracle's request.
- `ValidateResponse.api-key.json` (a key with a webhook and a membership), `ValidateResponse.admin-key.json`
  (the admin's legacy key) and `ValidateResponse.delegation.json` (an autonomous token acting for the
  admin: `is_admin` false, `person_is_admin` true), and `ValidateResponse.admin-account.json` (the admin
  account's own key: `admin_account` true, `max_concurrent` 0), and `ValidateResponse.session.json`
  (a signed-in browser's key: `credential_class` `session`).
- `InternalPaths.all.json`, and for each shape it names the answer about one stored account.
- `AdminPaths.all.json`, and what a sign-in sends and reads for one account.

## Validate
`node validate.mjs [--check]` — ajv2020 + ajv-formats, every golden against its `$def` (gate:schema).
Sealed in `meetings/shared/checks/seals/contracts.json` (gate:contract-version): an additive change re-seals with `pnpm seal:contracts` in its own pull request, read by a person; a breaking one is `identity.v2`.

_Governed by `shared/docs/docs/governance/architecture.mdx` (P1–P12). This folder owns one concern; its public surface is its `index`/contract; it may depend only on what the dependency-rules allow._
