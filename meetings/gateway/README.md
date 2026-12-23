# gateway — the public edge (Python)

## Purpose
The single public front door for the v0.12 control plane: it authenticates every request at
the edge (`x-api-key` → admin-api `/internal/validate` → injected `x-user-id`/`x-user-scopes`),
proxies the REST surface verbatim to meeting-api, and serves the `/ws` multiplex that fans live
redis channels into one authenticated socket. It is the v0.12 carve of the deployed
`services/api-gateway/main.py`, with collaborators (admin-api, downstream, redis) injected as
ports so the same shipped `create_app` runs in prod and under the conformance harness.

## Boundary (SoC)
**This is the single edge.** It is about: authentication, *verbatim* proxy to the domain APIs, and
**composition** across domains (`/ws` fan-in, and cookbook ops that orchestrate ≥2 domain contracts).
**It is never about:** the business logic of either domain. The two domains (`meetings`, `agent`) never
talk directly — they meet **here**, over published contracts (`api.v1`, `ws.v1`, `transcript.v1`,
`tool.v1`). See [`shared/docs/docs/architecture/control-plane.mdx`](../../shared/docs/docs/architecture/control-plane.mdx).

## Seams
| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| **calls** | `admin-api` | HTTP `POST /internal/validate` | `x-api-key` token → `{user_id, scopes, max_concurrent, webhook_*}` (fail-closed 401) |
| **calls** | `meeting-api` | HTTP proxy `/bots · /meetings · /transcripts · /recordings` | client request + injected `x-user-id`/`x-user-scopes`/`x-user-limits`, signed as `X-Vexa-Identity` with the Ed25519 key in `VEXA_GATEWAY_IDENTITY_SIGNING_KEY_FILE` (gateway-identity.v1); body + status returned verbatim |
| **calls** | `meeting-api` | HTTP `POST /ws/authorize-subscribe` | `/ws` subscribe authorization → `{authorized[], errors[]}` — at subscribe, and again every 15 s for each open socket's subscriptions (`subscription_revoked` on a refusal) |
| **calls** | `admin-api` | HTTP `POST /internal/validate`, every 15 s per open socket | the socket's key RE-RESOLVED: a key that no longer resolves closes the socket (`4401`); a changed membership re-derives its workspace status channels |
| **calls** | `meeting-api` | WS `/bot-accounts/sessions/{session_id}/vnc` (`src/gateway/vnc_relay.py`) | a bot-account sign-in session's live view (ADR-0049): the client's frames relayed verbatim both ways, opened with the same signed identity headers an HTTP forward stamps |
| **consumes** | `redis` (producers: meeting-api + collector) | sub `tc:meeting:{id}:mutable` · `bm:meeting:{id}:status` · `va:meeting:{id}:chat` | raw transcript / status / chat payloads, forwarded unchanged to the socket |
| **consumes** | `redis` stream (producer: signals) | read `sig:meeting:{id}` (only for a subscription that named `streams:["signals"]`, for the row the authorize hop granted) | transcript-signal annotations, sent as `meeting.signals` frames |
| **produces** | clients (dashboard, SDKs) | WS `/ws` (`ws.v1`) | `subscribed`/`unsubscribed`/`pong`/`error` control + type-tagged live data frames |
| **produces** | clients | HTTP `/bots`, `/meetings`, `/transcripts`, `/recordings`, `/auth/me`, `/health` (`api.v1`) | the frozen public REST surface |
| **publishes** | log sink | stdout, one JSON line per log | `logevent.v1` envelopes (auth + proxy spans) carrying the `X-Trace-Id` |

## Contracts
**Owns:** [`api.v1`](../shared/contracts/api.v1) (frozen public REST/OpenAPI surface) ·
[`ws.v1`](../shared/contracts/ws.v1) (the `/ws` multiplex protocol) ·
[`logevent.v1`](../shared/contracts/logevent.v1) (structured log envelope + `trace_id`). All sealed in
`meetings/shared/checks/seals/contracts.json`.
**Consumes:** its own `api.v1`/`ws.v1` shapes by-path at the edge; admin-api's `/internal/validate`
and meeting-api's `/ws/authorize-subscribe` are HTTP hops, not `*.v1` contracts.

## Route table and policy
Assembled at boot from each deployed domain's `routes.v1.json` (`src/gateway/routes_manifest.py`);
the edge declares only its own `/health` and `/auth/me`. A row carries its scopes and, with
`"delegation": true`, admits a worker's own delegation token (the MCP front door and the agent's
friction report; `src/gateway/delegation.py`); with `"mcp_reentry": true` it admits that token
only on the MCP's re-entry — the rows the MCP's tools call back into, and no others. A domain
fronted wholesale (the agent) declares `forward` — `{"edge_prefix": "/agent/", "upstream_prefix":
"/api/"}` — and the edge registers its rows from the manifest without naming any of them: the
catch-all, and a route of its own for every other row (literal, or with whole-segment `{name}`
parameters re-encoded like any path parameter). A meetings row is forwarded to its own path on
meeting-api, or to the `"upstream"` it names (`/user/webhook/deliveries` is meeting-api's
`/webhooks/deliveries`); the three meeting-bundle rows (`GET`/`POST /meetings/{meeting_id}/export`,
`POST /meetings/import`) are relayed as streams in both directions under their own deadline
(`BUNDLE_TIMEOUT`), every other meetings row through the buffered forward; every `{name}` in that target is filled under the same rule as a forwarded
row (`paths.forwarded_param`), and `{platform}` must be an api.v1 `Platform`. meeting-api reads the
same rows to check, on the route a request matched, the scopes this edge checked
(`meeting_api/route_scopes.py`). `mcp_reentry` is refused on a `{path:path}` catch-all. A meetings
row may end in one (the sign-in session's live-view files, `/bot-accounts/sessions/{session_id}/view/{path:path}`):
its tail is forwarded under the catch-all rule (`paths.tail_path`). The live view's websocket is not a
row — routes.v1 declares HTTP verbs — and is held to the scopes of `GET /bot-accounts/sessions/{session_id}`.

## The service door (flows)

Where `VEXA_FLOWS_SERVICE_KEY` is set, `python -m gateway` also serves `service_door.py` on
`VEXA_GATEWAY_SERVICE_DOOR_PORT` (8002), a listener no deploy surface publishes. It is the flows
tier's one way into the other domains: `FLOWS_OUTBOUND` lists every call flows makes, and the door
forwards those to agent-api, admin-api and crm-api over the internal tier, and to meeting-api with
the subject's identity signed here (scopes `bot`, `tx`). Anything else is `403`. Its `/to-flows`
leg takes the internal tier's calls into flows-api (`FLOWS_INBOUND`) and forwards them with the
flows key, so flows never holds `INTERNAL_API_SECRET`. Tests: `tests/test_service_door.py`.

## The validate hop when admin-api is unavailable
**How it works.** `AdminApiAuthorizer.resolve` (`src/gateway/adapters.py`) POSTs each credential to
admin-api `/internal/validate` with a 5 s budget. A hop that could not connect (`ConnectError`,
`ConnectTimeout`) never reached admin-api, so it is sent again after 0.5 s and then 1.5 s
(`VALIDATE_CONNECT_RETRY_BACKOFF`): an admin-api restart costs a request about 2 s instead of a 503.
Any other failure is answered at once: a read timeout means admin-api has the request and is slow,
and a pool timeout is this edge's own saturation, so neither is repeated. After the last retry, or
on any of those, the edge answers 503, never 401: no verdict was reached on the key.

**Why it complies.** Only a request admin-api never received is repeated, so no verdict is asked for
twice and a slow identity service gets no extra load. The edge stays fail-closed: no path admits a
credential without a 200 from `/internal/validate`. Tests: `tests/test_adapters_resolve.py`
(`test_a_connect_failure_that_recovers_resolves_the_key`,
`test_a_persistent_connect_failure_still_answers_unavailable`,
`test_a_hop_that_reached_admin_api_or_hit_this_edges_pool_is_not_retried`).

## Isolated evaluation
`tests/` holds unit evals (L2) over `create_app` with in-process fakes injected via `conftest.py`
(fake `Authorizer`, recording `DownstreamClient`, in-process `RedisBus`): `test_health`,
`test_proxy`, `test_multiplex`, `test_ratelimit`. The sealed-contract conformance (L1, every
frame/body validated against `api.v1`/`ws.v1`) lives in `tests/conformance/` and drives THIS package.
Run:

```bash
uv run pytest -q        # L2 unit; uv manages this package's own venv/deps
```

## Status
- ✅ delivered — edge auth (`x-api-key` → admin-api `/internal/validate`, fail-closed 401, scope 403, identity-header injection + spoof-strip)
- ✅ delivered — REST proxy to meeting-api (verbatim body+status; 502/504 on upstream fault)
- ✅ delivered — `/ws` multiplex (subscribe/unsubscribe/ping, downstream authorize, redis fan-in over `tc:`/`bm:`/`va:` channels)
- ✅ delivered — `/auth/me`, `/health`, per-user request rate limit (429), `logevent.v1` tracing
- ✅ delivered — bot accounts (ADR-0049): the `/bot-accounts` rows forwarded to meeting-api, and the sign-in session's live-view websocket relayed (key resolved as `/ws`; 4401 / 4403 / 4404 refusals)
- ⬜ planned — add a user scope to `/ws` (auto-subscribe `u:{user_id}:*` on auth) forwarding `meetings.changed` / `workspace.committed` / `routine.status`

## The edge and its neighbours

The single production edge of the control plane: it resolves the caller's `x-api-key`
(fail-closed), enforces per-route scopes, proxies the CORE REST surface to meeting-api
**verbatim**, and runs the `/ws` multiplex that fans per-meeting redis channels out to the
client over one socket. Python/FastAPI, hexagonal (collaborators injected as ports) so the
**shipped** `create_app` is the same code the O-API-1 conformance suite drives against fakes.

### Seams

| Direction | Neighbour | Via | What crosses |
|---|---|---|---|
| **produces** | the world (clients, dashboard) | `api.v1` (OpenAPI 3.1) | REST surface: `/bots`, `/transcripts`, `/meetings`, `/recordings`, `/auth/me`, `/health` |
| **produces** | the world | `ws.v1` (`/ws`) | subscribe/unsubscribe/ping ↔ `subscribed`/`unsubscribed`/`pong`/`error` + forwarded live frames |
| **calls** | identity / admin-api | HTTP `/internal/validate` + `/ws/authorize-subscribe` (via `Authorizer` port) | a bearer (API key, or a worker's `vxd_` delegation token — admitted on `/mcp`, on the MCP's own calls back in that carry the identity this edge signed onto that `/mcp` request as `X-Vexa-Internal-Mcp-Identity` — on the routes whose `routes.v1` row says `"mcp_reentry": true`, i.e. the ones the MCP's tools call — and on the worker harness's `POST /agent/friction` — nowhere else) → `{user_id, scopes, max_concurrent, webhook_*, delegation?}`; per-meeting subscribe authz |
| **calls** | meeting-api | HTTP forward (via `DownstreamClient` port) | proxied method/path/body + injected `x-user-*` identity headers, signed as `X-Vexa-Identity` ([`gateway-identity.v1`](../shared/contracts/gateway-identity.v1)) |
| **consumes** | redis (per meeting) | channels `tc:meeting:{id}:mutable` · `bm:meeting:{id}:status` · `va:meeting:{id}:chat` (via `RedisBus` port) | raw payloads forwarded verbatim to the subscribed socket |
| **assembles** | every domain | `mcp.tools.v1` manifests (read by [`meetings/clients/mcp`](../clients/mcp/)) | the union of the domains' tools, served on `/mcp`; each call goes back through this edge with the caller's credential |
| **produces** | observability sink | `logevent.v1` (stdout JSON) | one envelope per log line; `X-Trace-Id` minted at the edge, forwarded downstream |

### Contracts

**Owns:** [`meetings/shared/contracts/api.v1`](../shared/contracts/api.v1/) · [`meetings/shared/contracts/ws.v1`](../shared/contracts/ws.v1/) · [`meetings/shared/contracts/logevent.v1`](../shared/contracts/logevent.v1/) · [`meetings/shared/contracts/routes.v1`](../shared/contracts/routes.v1/) · [`meetings/shared/contracts/gateway-identity.v1`](../shared/contracts/gateway-identity.v1/) · [`meetings/shared/contracts/mcp.tools.v1`](../shared/contracts/mcp.tools.v1/) — all sealed in `meetings/shared/checks/seals/contracts.json` (gate:contract-version freezes the bytes).
**Consumes:** identity's admin-api HTTP surface (`/internal/validate`, `/ws/authorize-subscribe`) and the meeting-api redis channels above — neither is a `*.v1` it owns.

### Isolated evaluation

`meetings/gateway/tests/` — injected fakes (`conftest.py`), no network:

```bash
cd meetings/gateway && uv run pytest -q
```

L2 unit / L3 in-process integration: `test_health`, `test_proxy` (fail-closed auth, scope 403, verbatim passthrough, header injection), `test_multiplex` (subscribe→ack→forward, unsubscribe stops fan-in, ping/errors), `test_ratelimit`. The L1 contract + conformance layer lives in `meetings/gateway/tests/conformance/` (imports `create_app` from here).

### Status

- ✅ delivered — fail-closed `x-api-key` auth + `ROUTE_SCOPES` 403 enforcement
- ✅ delivered — catch-all tails (`/agent/{path}`, `/mcp/{path}`) stay under their prefix: a `.`/`..` segment (plain or encoded) or an encoded slash/backslash is a 400 before any forward; every other segment is re-encoded as data
- ✅ delivered — meeting routes forward to exactly the meeting-api route their `routes.v1` row names (its own path or `upstream`): `platform` must be an api.v1 `Platform` (else 422), a `.`/`..` `native_meeting_id` or an encoded slash/backslash is a 400 before any forward, and every other value (`?`, `#` included) is one encoded segment. meeting-api re-checks the signed scopes against the route it matched, from the same rows
- ✅ delivered — CORE REST proxy to meeting-api (verbatim body/status, identity-header injection, 502/504 upstream mapping)
- ✅ delivered — `/auth/me` caller identity + `/health` liveness
- ✅ delivered — `/ws` multiplex: subscribe-authz, per-meeting redis fan-in, unsubscribe/ping, error vocabulary
- ✅ delivered — `/ws` transcript signals: `streams:["signals"]` on subscribe follows `sig:meeting:{row}` for the row the authorize hop granted (`meeting.signals` frames); same access, re-authorization and revocation as the transcript
- ✅ delivered — `logevent.v1` tracing (`TraceMiddleware`, `X-Trace-Id` forwarding) + per-user rate limit
- ✅ delivered — fastapi-guard edge layer (`edge_guard.py`): per-IP throttle + auto-ban at the edge (REST-scoped; optional `/ws` hook via `GUARD_WS_ENABLED`). Off-by-default for self-hosted (`GUARD_ENABLED=false` on deploy surfaces; code default ON for deployments that set no value). The `/ws` guard is in-memory per-process: it does NOT share ban/rate-limit state with the Redis-backed HTTP `SecurityMiddleware`, and under `uvicorn --workers N>1` each worker keeps an independent WS ban set. With `GUARD_ENABLE_REDIS=false` AND `uvicorn --workers N>1` the HTTP rate-limit buckets and auto-bans are likewise per-process: the effective limit becomes `N × GUARD_RATE_LIMIT_RPM` and bans do not propagate across workers. Default OFF; opt-in via `GUARD_WS_ENABLED=true`.
- ⬜ planned — user-scoped `/ws` (auto-subscribe to `u:{user_id}:*` on auth)
- ⬜ planned — new `ws.v1` frame `meetings.changed`
- ⬜ planned — new `ws.v1` frame `workspace.committed`
- ⬜ planned — new `ws.v1` frame `routine.status`

## The gateway's packages

Houses the gateway lane's local packages:

- **`gateway/`** — the PRODUCTION edge: `gateway.create_app(authorizer, downstream, redis)`,
  the v0.12 carve of `services/api-gateway/main.py` (REST proxy, `/ws` multiplex, `/health`).
  Collaborators are injected as ports so the same app runs with real adapters in prod and
  injected fakes in tests.
- **`mcp/`** — the MCP edge (`vexa_mcp`, its own container): asks each deployed domain for its
  `mcp.tools.v1` manifest and serves the union as one tool surface, forwarding every call back
  through the gateway with the caller's credential.
- **`conformance/`** — the Group-6 behavioral-conformance harness for the sealed `api.v1` +
  `ws.v1` contracts. It imports `create_app` from `gateway/` and injects fakes, so every
  O-API-1 assertion drives the **shipped** app (not a hand-ported twin).

Import direction: conformance → gateway. The gateway package imports nothing from conformance.
