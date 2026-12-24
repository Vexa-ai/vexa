# contracts — published by `meetings`

Language-neutral contracts this domain owns (transcript · lifecycle · acts · invocation ·
transcription, what the bot sends to a transcription service and reads back ·
service-authority · bot-hot, what a deployment changes about its bots without a new image · session-profile, the authenticated bot's stored session and its write-back · the
native SDK's sdk-join and sdk-capture IPC). `mcp.tools.v1`, the manifest each domain gives the MCP edge,
is owned by the gateway: [`meetings/shared/contracts/mcp.tools.v1`](mcp.tools.v1/). Consumers reference them across the boundary (the legitimate seam); a domain
may depend on another domain's `contracts/` but never its internals. `gate:schema`
validates goldens ≡ schema.

## The public surface (gateway)

Contracts owned by the **gateway** domain (the world-facing edge), discovered + sealed by
the same machinery as every other `<domain>/contracts/<name>.v<N>` (gate:schema runs
`validate.mjs`; gate:contract-version freezes the `*.schema.json` bytes via
`meetings/shared/checks/seals/contracts.json`).

| Contract | Between | Status |
|---|---|---|
| [`api.v1`](api.v1/) | api-gateway / mcp / meeting-api → the world | **frozen ≡ vexa `main` api-gateway 1.5.0** (OpenAPI 3.1) |
| [`ws.v1`](ws.v1/) | api-gateway `/ws` → the world (live transcripts/status/chat) | **frozen ≡ vexa `main` `/ws`** (pinned by main's G5 WS gate test) |
| [`participant-audio.v1`](participant-audio.v1/) | bot → the address a customer saved (each participant's live sound over a WebSocket the bot opens) | sealed |
| [`logevent.v1`](logevent.v1/) | every service → logs (the structured log envelope + `trace_id`) | sealed |
| [`routes.v1`](routes.v1/) | each domain → gateway (`routes.v1.json`: the routes a domain asks the edge to serve, with each row's scopes and policy: `delegation`, `mcp_reentry`, `stream`, `forward`) | sealed; validate.mjs also holds every manifest in the repo |
| [`mcp.tools.v1`](mcp.tools.v1/) | each domain → the MCP edge (`mcp.tools.v1.json`: the tools a domain serves and the door behind each; `meetings/clients/mcp` assembles them) | sealed; validate.mjs also holds every manifest in the repo |
| [`gateway-identity.v1`](gateway-identity.v1/) | gateway → meeting-api / credential broker (`X-Vexa-Identity`, the Ed25519-signed identity on every forward; the gateway alone holds the private key) | sealed; the signer/verifier is vendored byte for byte (`gate:fact-parity`) |
| [`subject-ticket.v1`](subject-ticket.v1/) | meeting-api / the flows mail intake / the gateway → the gateway's flows service door (`X-Vexa-Subject-Ticket`, the producer-signed ticket that binds a flows call to the person whose event or grant caused it; each producer holds its own Ed25519 private key, the door only the public halves) | sealed; the module is vendored byte for byte (`gate:fact-parity`) |

The rule (MANIFEST §2): a back-compatible change re-seals (`pnpm seal:contracts`); a
breaking change opens `api.v2`, leaving `api.v1` until no consumer pins it.

## Identity

Versioned JSON Schema contracts the identity lane publishes: `identity.v1` — the scoped token,
access-decision and `/internal/validate` shapes; `delegation.v1` — the short-lived token a
service presents as the person it acts for (identity verifies; no service here mints one); `signin.v1` — sign-in admission and the admin claim between a
sign-in client and admin-api, whose reason vocabularies are generated into both sides (`signin.v1/gen.mjs`). A `.vN` dir is frozen once sealed in `meetings/shared/checks/seals/contracts.json`
(gate:contract-version); validate with `node identity.v1/validate.mjs` (gate:schema).

## Runtime

Language-neutral contracts this domain owns (JSON Schema + golden vectors). Consumers (other
domains, other languages, SDKs) reference these by path; `gate:schema` validates goldens ≡ schema.

## Deployment

Contracts owned by the **deploy** concern (P4 — a contract nests with its owner). Currently:

- **`execution-targets.v1`** — the host/user-specific execution-target & resource registry: where each plan
  stage may run and what external resources it needs (ADR-0020). Secrets are referenced, never inline (P14).
- **`flows.v1`** — the carrier census: every event type a flows engine may react to, with its one
  producing domain. A service's publish-edge settings name carriers registered here.
- **`config.v1`** — the per-service deployment-config contract (ADR-0026): each adopted service declares
  every env key it reads by class (`required-explicit` / `defaulted` / `capability`), vendors `preflight.py`
  verbatim as `config_preflight.py`, and refuses to boot on a missing required key. `gate:config-contract`
  ties declaration ≡ deploy surfaces (compose · helm · lite) ≡ code reads.
- **`outbound-url.v1`** — may a server fetch a URL somebody else supplied: the canonical `ssrf.py`, vendored
  verbatim into every Python image that fetches one, and the case table (golden) both the Python and the
  bot's TypeScript guard are held to. `gate:fact-parity` holds the copies (ADR-0044).
- **`meeting-bundle.v1`** — one meeting as a portable file any separate Vexa deployment can import: a zip
  with a manifest (a SHA-256 per file), the meeting, its transcript and annotations, and optional media and
  workspace parts, carrying nothing deployment-bound. meeting-api is its one writer (export) and its importer;
  the goldens include malicious bundles the Python importer and `validate.mjs` must refuse with the same
  code. It is a deploy contract because what it serves is the move between deployments.

Enforced by `gate:schema` + `gate:contract-version` (like every `*.vN`), plus `gate:execution-env`
(execution-targets.v1), `gate:config-contract` (config.v1) and `gate:fact-parity` (outbound-url.v1).
