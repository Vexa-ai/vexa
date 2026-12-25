# config.v1 — the per-service deployment-config contract

**Concern:** the machine-readable answer to *"is this deployment's configuration complete, and if
not, what exactly is missing?"* — asked **at boot** (fail loud, P18) and **at runtime** (typed
capability errors + `/health` rows), instead of discovered one incident at a time. The motivating
incidents, one per failure class: (1) a fresh stack answered `POST /bots` with a runtime 503
*"transcription requested but the STT service is not configured"* — absent config, discovered at
request time; (2) STT keys SET but the token 401-rejected — bots joined, audio captured, zero
transcripts, nothing surfaced; (3) `HOST_CLAUDE_CREDENTIALS` unset/dangling — *"Model inference
failed: Not logged in"* inside a spawned worker, mechanism documented nowhere. See ADR-0026
(*Boundary contracts across the three planes*).

**Surface:** `config.schema.json` (the shape) · `golden/` (the spec, P8) · `validate.mjs`
(gate:schema; also validates the LIVE service declarations via `--file`) · `preflight.py` (the
canonical shared boot validator every adopted service vendors verbatim).

## The declaration

Each adopted service ships a `config.v1.json` next to its code (vendored into its image), declaring
**every environment key it consumes**, one of four classes:

| class | boot behavior | runtime behavior |
|---|---|---|
| `required-explicit` | unset/empty ⇒ `preflight()` raises `ConfigError` naming every missing key — the deploy **refuses to boot** | n/a (it booted, so it is set) |
| `defaulted` | nothing to enforce — the documented `default` applies | n/a |
| `publish-edge` | never blocks boot | the key addresses (or authenticates to) another domain this service **hands facts to**, listed in `publishes_events`. Unset ⇒ that domain is not deployed here, the facts are dropped, and nothing else changes |
| `capability` | never blocks boot | the named capability's **tri-state** is computed from the env: `configured` / `not_configured` / `misconfigured` (mode=all: some-but-not-all member keys set; mode=any: alternative paths, ≥1 suffices). Capability-gated endpoints consult `capability_state(...)` and fail loud with a typed, actionable error; `/health` carries a `capabilities` object (ADDITIVE) |

**`publish-edge` exists because the sanctioned coupling mechanism was failing its own gate.**
A domain that hands a fact to flows reads `VEXA_FLOWS_API_URL`, and every env read must be declared — but
the three original classes all describe a value the service *needs*: `required-explicit` refuses the
boot without it, `defaulted` supplies one, `capability` gates endpoints on it. Declaring a publish
target as any of them asserts that **the publisher depends on the consumer**, which is the one thing
it must not do, and the reason identity can be the domain everyone else depends on. A dependency is
a call whose answer the caller needs; a publish is a fact handed over, best-effort and swallowed.
The class says that, and `publishes_events` names the carriers — each of which must be registered in
`meetings/shared/contracts/flows.v1/carriers.json` **owned by the declaring service's domain**, so
"who publishes this fact" is answerable from a declaration instead of from grep, and one carrier
keeps exactly one producer. A `publish-edge` key may not carry a `default`: a fallback address to
publish to, invented by us, in a deployment that deliberately runs no such domain.

Extra fields: `secret` (a credential, P14 — never logged/goldened), `targets` (which deploy
surfaces plumb the key — `compose`/`helm`/`lite`; **empty array** = an in-code dial deliberately not
exposed by any surface, still declared so the undeclared-read scan stays tight), and a top-level
`surface_only` list (keys a surface sets that the service does NOT read — documented drift with a
`reason`, so the check never silently ignores anything).

Extra fields, continued: **`forbidden_values`** — the published placeholder literals a deploy
surface once supplied for this key. A boot whose env holds one raises `ConfigError` the same way a
missing required key does. It exists because `required-explicit` cannot catch the commoner failure:
`INTERNAL_API_SECRET` was never *unset* on a stock deploy, compose supplied
`${INTERNAL_API_SECRET:-vexa-internal-secret}` — a literal in a public repository, and the exact
value the internal tier compared against — so every unconfigured deployment booted green sharing one
published secret. **A key that looks configured and is not is worse than one that is missing**, and
only the declaration knows which literals were ever shipped. The refusal names the KEY, never the
value.

**`type`, `minimum`, `maximum`, `former_values`** say what a set value must be: a whole number, a number, a
switch (`true`, `1`, `yes`, `on` and their opposites) or an http(s) address, and its range. A value that is not
that refuses the boot, and one message names every such key together with the missing ones, never a value. Empty
is unset. `former_values` are the values an earlier release read otherwise. Each keeps the meaning it had, with a
warning: a list when each meant the default, or an object that says what each meant, such as
`{"1": "false", "2m": null, "inf": "inf"}` (null is the default; a required setting has none, so there such a value
refuses the boot). An empty one is refused, since empty is unset. A yes/no setting's `former_values` hold in any
letter case; only `true` and `false` themselves are matched as written. Only `vexa_shared.settings_check` reads these four; `preflight.py` ignores them.

```json
{
  "contract": "config.v1",
  "service": "meeting-api",
  "keys": [
    { "key": "ADMIN_TOKEN", "class": "required-explicit", "secret": true,
      "description": "HS256-signs the per-spawn MeetingToken; unset, every POST /bots 500s" },
    { "key": "REDIS_URL", "class": "defaulted", "default": "redis://redis:6379/0",
      "description": "segment stream + status pub/sub" },
    { "key": "TRANSCRIPTION_SERVICE_URL", "class": "capability", "capability": "stt",
      "description": "STT endpoint the spawned bot transcribes against" }
  ],
  "capabilities": {
    "stt": { "description": "spawned bots can transcribe", "mode": "all",
             "when_unconfigured": "POST /bots with transcribe_enabled=true answers a typed 503",
             "probe": { "kind": "http", "timeout_s": 2, "ttl_s": 60,
                        "http": { "method": "POST", "url_key": "TRANSCRIPTION_SERVICE_URL",
                                  "path": "/v1/audio/transcriptions",
                                  "auth_key": "TRANSCRIPTION_SERVICE_TOKEN",
                                  "unauthorized_statuses": [401, 403] } } }
  }
}
```

## Live probes — set values must also WORK

Env presence is not configuration (incident 2: a SET-but-rejected STT token silently produced
transcript-less meetings). A capability may declare a **probe** (`$defs/Probe`), one cheap
verification, two kinds:

- **`http`** — one authenticated request (`Authorization: Bearer <auth_key>`) to
  `<url_key><path>`. An `unauthorized_statuses` answer (default 401/403), an `exhausted_statuses` or
  `invalid_statuses` answer, or a network failure/timeout ⇒ **misconfigured** with a reason. A probe that
  reads the model list (`discover_model`) needs a 200. A 5xx is unhealthy in the shared check
  (`shared/library`) and in meeting-api's check of a saved speech key; `preflight.py` here, its copies in
  the credential broker and the brain's broker, and the identity service's own check still read it as
  ok on any other probe. ANY other status (400/405/…, and 404 where `invalid_statuses` does not list it)
  proves the endpoint is reachable and the credential accepted ⇒ ok.
- **`file`** — a credentials file as visible to THIS service: the `path_key`'s own path, then any
  `fallback_paths` (in-container mirror mounts of a docker-HOST path — see the runtime's
  `HOST_CLAUDE_CREDENTIALS`). A regular, readable, non-empty JSON file ⇒ ok; a DIRECTORY (docker's
  bind-mount of a MISSING host path — the 'Not logged in' signature), unreadable, or non-JSON ⇒
  **misconfigured**. Skipped (not failed) when `path_key` is unset and the capability is satisfied
  by another key (mode=any).

**Cadence:** once at boot (`preflight()` — logged, never boot-blocking) and lazily on `/health`
when the cached verdict is older than `ttl_s` (default 60s; `timeout_s` default 2s stays under the
deploy healthcheck timeouts). Probe failure demotes the `/health` row to `misconfigured`; it never
flips the service's own `status`, and the request-path oracle (`capability_state`) stays pure —
no probe I/O rides a spawn.

## The preflight (boot)

`preflight.py` here is the **canonical copy**; each service vendors it verbatim as
`config_preflight.py` next to its declaration (`gate:config-contract` enforces byte-equality — the
services share the contract, not a package dependency, P2). At boot the service calls
`preflight()`: missing required-explicit keys ⇒ one `ConfigError` naming them all; capability
states (+ probe verdicts) are logged. At runtime `capability_state("stt")` /
`missing_capability_keys("stt")` drive the typed gate errors, and `capability_health()` feeds the
`/health` rows. Env-level state is computed from the env **at call time** (no boot snapshot).

## gate:config-contract (`pnpm gate:config-contract`)

For every adopted service (meeting-api, runtime and the others that ship a `config.v1.json`):

1. the declaration conforms to `config.schema.json` (this dir's `validate.mjs --file`);
2. the vendored `config_preflight.py` is byte-identical to the canonical `preflight.py`;
3. **declaration → surfaces:** every key appears in each deploy surface its `targets` names
   (compose: the service's `environment:` block; helm: a
   `- name: KEY` in the service's deployment template; lite: the service's supervisord
   `environment=` line or an `entrypoint.sh` export);
4. **surfaces → declaration:** every key a surface sets on the service is declared (or listed in
   `surface_only` with a reason) — a tight infra allowlist (`PYTHONPATH` etc.) is documented in the
   gate;
5. **undeclared-read scan:** every literal `os.getenv` / `os.environ` read in the service's source
   names a declared key;
6. **publish edges → the carrier census:** every carrier a `publish-edge` key names is registered in
   `meetings/shared/contracts/flows.v1/carriers.json`, owned by the declaring service's domain. Green on
   an absent census. Without this, `publishes_events` would be a comment.

## Adopters

| service | declaration | boot hook |
|---|---|---|
| meeting-api | `meetings/meeting-api/vexa_meeting_api/machinery/infra/config.v1.json` | `__main__._require_config` → `preflight()` |
| runtime | `meetings/runtime/vexa_runtime/service/config.v1.json` | `__main__.build_production_app` → `preflight()` |

| dashboard (by family) | `meetings/clients/dashboard/config.v1.json` | none — TypeScript; reads scanned as `process.env.KEY` |

Other services adopt by shipping a declaration + the vendored preflight and registering in the
gate's `CONFIG_ADOPTED` table. A service may adopt BY FAMILY (`families` in that table): checks 4 and
5 then hold only keys with those prefixes, so one family is held on every surface in both directions
while the rest of the service's environment stays its backlog. The dashboard is adopted that way for
its sign-in settings (`SMTP_*`, `AZURE_AD_*`, `ALLOW_REGISTRATIONS`); it has no Python preflight to vendor (check 2).

**Depends on:** nothing (a leaf contract; the preflight is stdlib-only). Consumed by: the three
planes' boot paths, `shared/checks/gates.mjs` (`gate:config-contract`), and the deploy surfaces it keeps
honest.

### Checking self-hosted speech services without inference

With `TRANSCRIPTION_HEALTH_PROBE=models`, meeting-api checks the configured
`TRANSCRIPTION_MODEL` (default `whisper-1`) via an authenticated
`GET /v1/models` during routine health refreshes. Set this in Compose or Lite
only if the backend lists its models without loading them. The lookup uses
the same base URL, including any path prefix, and accepts a full transcription
URL. A 200 response must list the exact ID in `data`. Look for `check=models`
in the returned probe. Missing or invalid data fails without submitting audio.
The result is cached for at most 60 seconds and the request timeout is capped
at three seconds.

Boot and forced preflight still send an audio sample. Discovery cannot prove
that inference works or that a metered account has credit. Leave the default
`audio` for providers that need continuous end-to-end checks.

An HTTP 5xx answer to the audio sample is `unreachable`: `/health` shows the
capability as misconfigured, and bots are still accepted.
