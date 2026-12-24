# meetings/shared/deploy/compose — the Compose stack (P4)

`docker-compose.yml` brings up the infra (`postgres:17-alpine`,
`valkey/valkey:8-alpine`, `storage` (versitygw) + `storage-init`) and the long-running services below, each with a
slim image of its own:

| service      | build context                          | host port | entrypoint                         |
|--------------|----------------------------------------|-----------|------------------------------------|
| admin-api    | repo root, `meetings/identity/Dockerfile` | 18057  | `python -m vexa_identity`          |
| runtime      | repo root, `meetings/runtime/Dockerfile` | 18090   | `python -m vexa_runtime`           |
| meeting-api  | repo root, `meetings/meeting-api/Dockerfile` | 18080 | `python -m vexa_meeting_api`     |
| gateway      | repo root, `meetings/gateway/Dockerfile` | 18056   | `python -m vexa_gateway`           |
| dashboard    | repo root, `meetings/clients/dashboard/Dockerfile` | 13000 | the web interface (Next.js) |
| mcp          | `meetings/clients/mcp`           | 18010     | the MCP transport                  |

### Networks

The control plane shares the `vexa` network. Nothing the runtime spawns joins it: meeting bots go on
`bots` (`DOCKER_NETWORK` — meeting-api, redis, storage) and reach neither the runtime, Postgres, admin-api
nor the dashboard. A service you add that a bot must reach joins that network. The runtime's own API requires
`RUNTIME_API_TOKEN`, which only meeting-api holds, and Postgres refuses to start on an
empty or published `DB_PASSWORD` (`make rotate-db-password` moves an existing install off one).

### An external flows engine

This stack runs no flows engine; it can work with one you run. Set `VEXA_FLOWS_API_URL` to its address
and `VEXA_FLOWS_API_KEY` to its operator key: `admin-api` and `meeting-api` publish their facts to it, and
`mcp` lists the tools of its `/.well-known/mcp-tools.json`. Unset (the default), none of that happens.

The engine calls back through the gateway's **service door**, port 8002 of the compose network, which is
never published: attach the engine to the `vexa` network and give it the same `VEXA_FLOWS_SERVICE_KEY` as the
gateway. The door forwards only the calls on the flows allow-list
(`meetings/gateway/vexa_gateway/service_door/app.py`) and refuses the rest. Its mail intake signs with the key in
the `subject-ticket-mail-key` volume, mounted read-only at `/run/vexa-subject-ticket`.

**First run.** `make up` creates the account `self-host@vexa.ai` and prints its API key.
`make signin-link` prints a dashboard sign-in link for it, valid for 15 minutes;
`make signin-link EMAIL=you@example.com` prints one for another address and creates the account when
it does not exist.

**Who may sign in.** Only accounts that exist, until `ALLOW_REGISTRATIONS=true` lets a sign-in create
one (`ALLOWED_EMAIL_DOMAINS` narrows that to your domains). A sign-in list (`VEXA_SIGNIN_ALLOW`) decides
instead of both. The doors are Google and Microsoft,
or, with neither configured, the emailed link (it needs `VEXA_MAIL_SMTP_HOST`, a sender in
`_FROM` or `_USER`, and `_USER` with `_PASSWORD` when the relay asks for a login).
An address Google or Microsoft did not confirm is refused.

Every service answers `GET /health` and carries a compose healthcheck; `depends_on` waits on
`condition: service_healthy` so the bring-up is ordered. The `runtime` mounts
`/var/run/docker.sock` and spawns the bot (`BROWSER_IMAGE=vexaai/vexa-bot:${IMAGE_TAG}`, published — a
reference, never built here; never point it at the published `vexaai/vexa-bot:dev`, which is the
old 0.10 line and incompatible with this stack's `lifecycle.v1`) on demand; it is not a
long-running compose service.

Each bot container is created by the runtime, not by compose, so its hardening is set there (the
Docker API's `HostConfig`, the fields compose's `cap_drop`/`security_opt` set): every capability
dropped, `no-new-privileges`, and a seccomp profile that lets the bot's Chromium build its sandbox
(`meetings/runtime/vexa_runtime/backends/process/seccomp-userns.json`: Docker's default profile plus user
namespaces, for the bot's own container only). The bot image runs as a non-root uid (10002), which
Chromium's sandbox requires; each bot logs `Chromium runs with its sandbox`, or why it does not.

**No CPU or memory limit.** Docker runs each bot without one. The `RUNTIME_BOT_CPU*`, `RUNTIME_BOT_MEMORY_MB*` and
`RUNTIME_DISCORD_BOT_*` settings size bots on Kubernetes only; when one is set here, the runtime names it in its log at start and
bots run as before. Size the host for the bots it runs at once.

## Usage

```bash
./meetings/shared/deploy/compose/mint-dev-env.sh   # seeds .env, mints the secrets the services refuse to boot without; sets DOCKER_GID on Linux; then edit ports
docker compose -f meetings/shared/deploy/compose/docker-compose.yml build
docker compose -f meetings/shared/deploy/compose/docker-compose.yml up -d
# poll until healthy, then:
curl -sf http://localhost:18056/health   # gateway
docker compose -f meetings/shared/deploy/compose/docker-compose.yml down
```

`make -C meetings/shared/deploy/compose down` removes containers and keeps data volumes. To deliberately delete
the database, recordings and Redis data, use
`make -C meetings/shared/deploy/compose destroy DESTROY=yes`. `make -C meetings/shared/deploy/compose help` lists both commands.

Storage readiness checks the same endpoint as meeting-api (`S3_ENDPOINT`, else `MINIO_ENDPOINT`
with `MINIO_SECURE`), creates the bucket if absent, and verifies a PUT/GET/DELETE probe outside
`recordings/`. Any failure prevents meeting-api from starting. After a MinIO upgrade, old
recordings stay in the old volume and do not play back from the new storage until copied with
`make -C meetings/shared/deploy/compose migrate-storage`. Update `.env`'s old endpoint to `storage:9000` as shown
in the [upgrade guide](../../../../shared/docs/docs/upgrade-from-minio.mdx).

`.env.example` documents every variable (faithful to the 0.11 `meetings/shared/deploy/compose` names: `DB_*`,
`REDIS_URL`, `ADMIN_TOKEN`, `INTERNAL_API_SECRET`, `MINIO_*`, `BROWSER_IMAGE`,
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
