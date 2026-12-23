# meetings/shared/deploy/compose — the v0.12 control-plane stack (P4)

`docker-compose.yml` brings up the v0.12 control plane: the infra (`postgres:17-alpine`,
`valkey/valkey:8-alpine`, `storage` (versitygw) + `storage-init`) and the long-running services below, each building its own
slim image from `<service>/Dockerfile`:

| service      | build context                          | host port | entrypoint                         |
|--------------|----------------------------------------|-----------|------------------------------------|
| admin-api    | `meetings/identity`     | 18057     | `python -m admin_api`              |
| runtime      | `meetings/runtime`                         | 18090     | `python -m runtime_kernel`         |
| meeting-api  | `meetings/meeting-api`   | 18080     | `python -m meeting_api`            |
| agent-api    | `core/agent/services/agent-api`        | 18100     | `uvicorn control_plane.api`        |
| gateway      | `meetings/gateway`        | 18056     | `python -m gateway`                |
| dashboard    | repo root, `meetings/clients/dashboard/Dockerfile` | 13000 | the web interface (Next.js) |
| mcp          | `meetings/clients/mcp`           | 18010     | the MCP transport                  |
| flows-api    | repo root, `core/flows/Dockerfile`     | 18200     | `python -m flows_integrations.flows_api` |
| flows-mailbox| repo root, `core/flows/Dockerfile`     | —         | `python -m flows_integrations.mailbox` (profile `mailbox`) |

### Networks

The control plane shares the `vexa` network. Nothing the runtime spawns joins it: meeting bots go on
`bots` (`DOCKER_NETWORK` — meeting-api, redis, storage) and agent workers on `workers`
(`DOCKER_WORKER_NETWORK` — the gateway, redis, flows-api, and the optional `llm-shim` / `searxng`).
Neither reaches the runtime, Postgres, admin-api, agent-api or the dashboard. A service you add that a
bot or worker must reach joins the matching network. The runtime's own API requires
`RUNTIME_API_TOKEN`, which only agent-api and meeting-api hold, and Postgres refuses to start on an
empty or published `DB_PASSWORD` (`make rotate-db-password` moves an existing install off one).

### flows, and what it replaces

`flows-api` is the reaction engine's HTTP surface and one of the domains the MCP assembly asks for
a tool manifest: `mcp` fetches `/.well-known/mcp-tools.json` from it, so a stack
that runs flows serves flows' tools on the one MCP surface, and one that does not simply serves
fewer. Before this service existed the engine ran as HOST processes beside the stack and `mcp` was
pointed at the docker BRIDGE ADDRESS of that host lane — a host-specific IP written into a
deployment, for a service the deployment did not run. `FLOWS_API_URL` now defaults to
`http://flows-api:8200`; set it to point at a flows elsewhere, or set it EMPTY to run a deployment
that genuinely does not carry the domain.

An existing deployment that reaches flows through such a bridge keeps working: its
`VEXA_FLOWS_API_URL` override still wins over the new default, so the host lane and any listener
in front of it retire on the operator's own schedule, after the stack is cut over — not on the day
this merges.

`flows-mailbox` is the inbound mail lane (IMAP poll → `POST /events`), the same image under a
different command and with the same environment. It is behind the `mailbox` COMPOSE PROFILE and
therefore off by default, because mail is an optional intake: a lane started without real IMAP
credentials restart-loops and reads as a broken stack. Turn it on with `--profile mailbox` (or
`COMPOSE_PROFILES=mailbox`) once `VEXA_MAIL_ADDR` and `VEXA_MAIL_APP_PASSWORD` are set. It reads any
IMAP server — `VEXA_MAIL_IMAP_*` names one (an on-premises Exchange, for example); unset is the Gmail
preset. See `shared/docs/docs/flows/mailbox.mdx`. Do not
scale it — the IMAP cursor is single-writer by design.

Two things flows will refuse, and both are deliberate: it will not start without
`VEXA_FLOWS_API_KEY` and `VEXA_FLOWS_SERVICE_KEY` (a weak default makes an unconfigured
deployment look configured), and it will refuse to compose a mailed link when
`VEXA_UI_URL` is unset — at the link, not at boot, because a deployment may legitimately have no
chat page. Every key it reads is declared in `core/flows/src/config.v1.json` and checked against
this file by `gate:config-contract`.

Flows holds no `INTERNAL_API_SECRET` and no `ADMIN_TOKEN`. Its one credential,
`VEXA_FLOWS_SERVICE_KEY` (the gateway holds the same value), opens the gateway's **service door**
on port 8002 of the compose network — never published. The door forwards only the calls on the
flows allow-list (`meetings/gateway/src/gateway/service_door.py`) and refuses the rest;
the signals service reaches flows-api through the same door (`/to-flows`), so flows
never receives the internal secret.

**First run.** `make up` creates the account `self-host@vexa.ai` and prints its API key.
`make signin-link` prints a dashboard sign-in link for it, valid for 15 minutes;
`make signin-link EMAIL=you@example.com` prints one for another address and creates the account when
it does not exist.

**Who may sign in.** Only accounts that exist, until `ALLOW_REGISTRATIONS=true` lets a sign-in create
one (`ALLOWED_EMAIL_DOMAINS` narrows that to your domains). A sign-in list (`VEXA_SIGNIN_ALLOW`) decides
instead of both. The doors are Google and Microsoft,
or, with neither configured, the emailed link (it needs `VEXA_MAIL_SMTP_HOST`, `_USER` and `_PASSWORD`).
An address Google or Microsoft did not confirm is refused.

Every service answers `GET /health` and carries a compose healthcheck; `depends_on` waits on
`condition: service_healthy` so the bring-up is ordered. The `runtime` mounts
`/var/run/docker.sock` and spawns the bot (`BROWSER_IMAGE=vexaai/vexa-bot:${IMAGE_TAG}`, published — a
reference, never built here; never point it at the published `vexaai/vexa-bot:dev`, which is the
old 0.10 line and incompatible with this stack's `lifecycle.v1`) on demand and the per-dispatch
agent worker (`vexaai/vexa-agent-worker:${IMAGE_TAG}`, a `build-only` compose profile); neither is a
long-running compose service.

Each bot container is created by the runtime, not by compose, so its hardening is set there (the
Docker API's `HostConfig`, the fields compose's `cap_drop`/`security_opt` set): every capability
dropped, `no-new-privileges`, and a seccomp profile that lets the bot's Chromium build its sandbox
(`meetings/runtime/src/runtime_kernel/seccomp-userns.json`: Docker's default profile plus user
namespaces, for the bot's own container only). The bot image runs as a non-root uid (10002), which
Chromium's sandbox requires; each bot logs `Chromium runs with its sandbox`, or why it does not.

## Usage

```bash
./deploy/compose/mint-dev-env.sh   # seeds .env, mints the secrets the services refuse to boot without; sets DOCKER_GID on Linux; then edit ports
docker compose -f meetings/shared/deploy/compose/docker-compose.yml build
docker compose -f meetings/shared/deploy/compose/docker-compose.yml up -d
# poll until healthy, then:
curl -sf http://localhost:18056/health   # gateway
docker compose -f meetings/shared/deploy/compose/docker-compose.yml down
```

`make -C meetings/shared/deploy/compose down` removes containers and keeps data volumes. To deliberately delete
the database, recordings, Redis data and agent workspaces, use
`make -C meetings/shared/deploy/compose destroy DESTROY=yes`. `make -C meetings/shared/deploy/compose help` lists both commands.

Storage readiness checks the same endpoint as meeting-api (`S3_ENDPOINT`, else `MINIO_ENDPOINT`
with `MINIO_SECURE`), creates the bucket if absent, and verifies a PUT/GET/DELETE probe outside
`recordings/`. Any failure prevents meeting-api from starting. After a MinIO upgrade, old
recordings stay in the old volume and do not play back from the new storage until copied with
`make -C meetings/shared/deploy/compose migrate-storage`. Update `.env`'s old endpoint to `storage:9000` as shown
in the [upgrade guide](../../../../shared/docs/docs/upgrade-from-minio.mdx).

`.env.example` documents every variable (faithful to the 0.11 `meetings/shared/deploy/compose` names: `DB_*`,
`REDIS_URL`, `ADMIN_TOKEN`, `INTERNAL_API_SECRET`, `MINIO_*`, `BROWSER_IMAGE`/`AGENT_IMAGE`,
`DOCKER_GID`, `*_HOST_PORT`).

## Smoke probe — "is this install actually working?"

```bash
make probe                       # from the repo root (compose is the default surface)
```

Drives the ONE full journey through the gateway front door — spawn → schedule → boot → join →
transcribe → live-view → stop — then sweeps every component's logs once. Each stage prints
Expected / Actual / Verdict; a red stage names where the journey broke and fails the command.
With the mock bot as `BROWSER_IMAGE` (`mock-bot:dev`) the journey is a deterministic green,
transcript included; with the real bot it drives a dead synthetic meeting to a truthful named
`join_failure`. See `meetings/shared/deploy/compose/probe.sh` (a wrapper over `shared/checks/probe/journey.sh`).
