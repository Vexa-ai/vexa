# admin-api — users + API tokens (Python)

The identity control plane: the `User` + `APIToken` source-of-truth and the HTTP surface that
mints, resolves, and **validates** scoped tokens. Its one job is to be the **gateway's authz
oracle** — `/internal/validate` turns a raw token into `{user_id, scopes, email, …}` so every other
service stays out of the identity business. Python because it carves the parent admin-api
(`libs/admin-models` + FastAPI) clean onto the v0.12 backing stack.

## Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| **calls** | terminal / dashboard login | `GET /admin/users/email/{email}` | resolve a returning user by email (find-or-create) |
| **calls** | terminal / dashboard login | `POST /admin/users` · `POST /admin/users/{id}/tokens` | create user · mint a scoped session token |
| **consumes** | terminal sign-in doors | `POST /internal/signin-admission` | `{email}` → `{admitted, why}`: an existing user, the admin, or an address on the sign-in allow-list (`VEXA_SIGNIN_ALLOW` + the `signin.allow` setting); anybody while no admin is claimed (Vexa-ai/vexa#1783) |
| **consumes** | the terminal's OAuth door | `PUT /internal/users/{id}/provider-subject` | `ProviderSubjectBindRequest {subject}` (`google:<sub>`, `microsoft:<tid>:<oid>`) → `{bound: first\|same}`; `409` when the account is bound to another identity of that provider (signin.v1, `app/provider_subjects.py`). The first Google or Microsoft sign-in to an account records the subject in `users.data.provider_subjects`; a later one must carry the same |
| **consumes** | the terminal's redeem door | `POST /internal/signin-links/redeem` | `SigninLinkRedeemRequest {jti, expires_at}` → `{first: true}` the first time; `409` already redeemed or expired; `503` the record could not be written (signin.v1, `app/signin_links.py`). The record is `vexa:signin-link:redeemed:<jti>` in the service Redis until the link expires, so an emailed link signs in once across every terminal replica |
| **consumes** | the gateway, flows, the terminal's server | `POST /internal/validate` | `ValidateRequest {token}` → `ValidatedIdentity {user_id, scopes, max_concurrent, email, email_verified, is_admin, webhook_*?, workspaces?}` (fail-closed; `app/validate.py`). A worker's delegation token (`vxd_…`, verified with `VEXA_MCP_DELEGATION_SECRET`) answers the same shape with scopes `bot`+`tx`, no admin role, the dispatch's ceiling as `delegation`, and `person_is_admin` — whether the person it acts for is the instance admin (a fact about them, never a role the worker holds) |
| **consumes** | the terminal's admin settings editor | `GET/PUT /internal/settings/{key}` | the platform-wide defaults (`models`, `transcription`, `setup`, `diagnostics`, `signin`) → `PlatformSettingResponse {key, value, env?, env_problems?}` (`app/platform_settings.py`) |
| **calls** | bot/worker clients | `X-API-Key` on `/user/*` | user-tier self-serve (webhook config in `user.data`) |
| **produces** | the MCP edge (`meetings/clients/mcp`) | `GET /.well-known/mcp-tools.json` (open) + `/openapi.json` | identity's tool manifest, [`vexa_identity/mcp.tools.v1.json`](vexa_identity/mcp.tools.v1.json): `settings`, `settings_set`, `workspace_regime`, `workspace_regime_set` on `GET/PUT /user/settings` and `/user/workspace-regime` |
| **produces** | Postgres (backing stack) | SQLAlchemy `users` · `api_tokens` | the identity tables (one `Base`, FK `api_tokens.user_id → users.id`) |
| **reads** | agent-api, through the service Redis (`REDIS_URL`) | `EXISTS vexa:delegation:live:<jti>`, `EXISTS vexa:delegation:revoked:<jti>` | whether agent-api still holds a worker's delegation token live and has not revoked it when its unit ended (`app/delegation_revocation.py`); a token without its live key is refused; asked only for a `vxd_` whose signature verified, and a store it cannot read refuses that token with 503 — API keys never read it |

## Contracts

**Owns:** [`meetings/shared/contracts/identity.v1`](../shared/contracts/identity.v1) — `ScopedToken`
(`subject`, `scopes[]` ∈ `{bot,tx,browser}`, `expires_at`), `AccessDecision` (default-deny verdict),
`ResourceKind` — and [`meetings/shared/contracts/signin.v1`](../shared/contracts/signin.v1), the sign-in
admission and admin-claim wire (`app/signin_wire.py` is generated from it). Both sealed in
[`shared/checks/seals/contracts.seal.json`](../../shared/checks/seals/contracts.seal.json).
Token prefix/scope rules live in `vexa_identity/token_scope.py` (`VALID_SCOPES`, `vxa_<scope>_…`).
A presented key is found by its SHA-256 (`vexa_identity/people/key_hash.py`); the values stay stored until an
operator runs `python -m admin_api.erase_key_values`, which has no way back
([MIGRATION-0013](vexa_identity/schema/MIGRATION-0013-token-hash.md)).

**Consumes:** none — this is the root of the identity domain; it produces the token others validate.

## Isolated evaluation

`tests/` are the Group-1 backing-stack evals — ephemeral testcontainers Postgres + Redis, no live
stack (`conftest.py` skips if Docker is absent). `test_stack_admin_api.py` drives the full surface;
`test_health.py` is the pure-liveness probe.

```bash
uv run pytest -q     # L3 integration (testcontainers Postgres) · L1 health
```

## Status

- ✅ delivered — `User` + `APIToken` tables (one `Base`, v0.12 carve)
- ✅ delivered — admin tier: `POST /admin/users`, `GET /admin/users/email/{email}`, `POST /admin/users/{id}/tokens`, `DELETE /admin/tokens/{id}`
- ✅ delivered — `/internal/validate` authz oracle → `ValidatedIdentity`, fail-closed, expiry-rejecting, `last_used_at` bump; also resolves a worker's delegation token
- ✅ delivered — sign-in allow-list: `POST /internal/signin-admission` + the `signin` platform setting (`app/signin_allow.py`; exact addresses and `@domain` entries; env `VEXA_SIGNIN_ALLOW` merged in)
- ✅ delivered — scoped/multi-scope/expiring token mint (`vxa_<scope>_…`, `VALID_SCOPES`)
- ✅ delivered — user tier self-serve: `/user/webhook`, `/user/calendar(s)`, `/user/models`, `/user/transcription`
- ⬜ planned — `/internal/validate` also returns the canonical `subject` (`u_<user_id>`)
- ⬜ planned — the find-or-create-user + mint-token flow backs the terminal login (Google + dev type-any-email)

## The identity lane

### Purpose
The identity lane owns **who you are** and **what you may do** for the whole platform: it
authenticates opaque API tokens to a `User`, decides ownership/scope access (default-deny, P20),
and brokers scoped credentials. It has two parts — the live DB-backed
`meetings/identity` (users · scoped tokens · `/internal/validate`, the one auth oracle) and the
pure, DB-free `src/identity_core` reference library — both honoring the frozen `identity.v1` wire
shape. Python because the gate stack (`gate:python` / `gate:stack`) and the admin-api token model
already live here.

### Seams
| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| produces | `meetings/gateway` (+ any hop) | HTTP `POST /internal/validate` (`X-Internal-Secret`, fail-closed) | raw token → `{user_id, scopes, max_concurrent, email, webhook}`; gateway injects `X-User-ID` downstream |
| consumes | end users / dashboard | HTTP `X-API-Key` (user tier) / `X-Admin-API-Key` (admin tier) | self-serve token use; user/token CRUD |
| produces | any guarded read path | `identity.v1` `AccessDecision` (`canAccess` port) | allow/deny verdict + stable `reason` for `meeting_transcript \| recording \| ws_subscribe` |
| produces | workers needing credentials | `src/identity_core/secrets.py` `SecretsPort` (P15) | a scoped credential whose raw value never hits repr/logs/audit |
| produces | `core/agent`, `meetings/runtime` consumers | `identity.v1` `ScopedToken` value object | validated subject + scopes + expiry — the identity that travels in a worker's `env` |

### Contracts
**Owns**, each sealed in the root `shared/checks/seals/contracts.seal.json`, with goldens beside the schema:

- [`identity.v1`](../shared/contracts/identity.v1) — `ScopedToken`, `AccessDecision`, `ResourceKind`.
- [`delegation.v1`](../shared/contracts/delegation.v1) — the short-lived token a worker presents as the person it
  acts for; agent-api mints it, identity verifies it.
- [`signin.v1`](../shared/contracts/signin.v1) — sign-in admission and the administrator claim, between the
  terminal's server and admin-api.

**Consumes:** none — identity is the root of the trust graph; it reads no other lane's `*.v1`.

### Isolated evaluation
- **`tests/`** — pure `identity_core` evals (L1 contract · L2 unit): access deny-tests, token
  mint/validate, secrets-broker non-leak, `identity.v1` golden conformance. Run from `identity/`:
  ```bash
  uv run pytest -q
  ```
- **`meetings/identity/tests/`** — the service's own suite; the tests that need Postgres or Redis start
  them with testcontainers and skip when Docker is absent:
  ```bash
  cd meetings/identity && uv run pytest -q     # or: pnpm gate:stack
  ```

## The identity services

Long-running identity-domain services (each its own deployable). Today: `admin-api/` — users,
scoped API tokens, and the gateway's `/internal/validate` authz oracle.
