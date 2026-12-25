# Vexa Lite

The whole control plane in **one container**. The simplest way to self-host — `make lite`
from the repo root provisions PostgreSQL + a storage sidecar (versitygw) and runs everything else in a single image.

## Why

Everything except the datastores runs in one container — gateway, admin, meeting-api, runtime,
MCP server, dashboard, redis, and the X11/audio stack. No Docker socket, no per-service
containers. The runtime uses the **process backend**: meeting bots run as
**child processes** inside the container, not socket-spawned containers.

- One app container instead of one per service and bot
- Full API + dashboard + meeting bots
- No GPU required — transcription runs via an external API (or your own GPU service)

## Quick start

From the repo root:

```bash
make lite
```

Provisions PostgreSQL and storage (versitygw) sidecars, pulls/builds the lite image, starts everything on the
`vexa-lite-net` bridge network, and probes the front doors. Set `TRANSCRIPTION_SERVICE_URL` /
`TRANSCRIPTION_SERVICE_TOKEN` in the repo-root `.env` for transcripts (get a token at
`vexa.ai/account`, or self-host the transcription service on a GPU).

### Transcripts with no token and no GPU — `LOCAL_STT=1`

```bash
make -C meetings/shared/deploy/lite up LOCAL_STT=1
```

Runs a bundled **faster-whisper CPU server on the tiny model** (`vexa-lite-whisper`) on the same
network and **auto-wires `TRANSCRIPTION_SERVICE_URL`** to it — real transcripts out of the box,
slower than a GPU but zero setup. This is also how a **witness / human-eval box** always comes up
with transcription ready. Verify it end-to-end (synthesize speech → transcribe):

```bash
make -C meetings/shared/deploy/lite stt-smoke        # ✓ local STT transcribes (model=whisper-1 → words)
```

Override the model or image for more accuracy: `WHISPER_MODEL=Systran/faster-whisper-small.en`, or
another image, a GPU one for example, via `WHISPER_IMAGE=...`. (The client sends `model=whisper-1`, the OpenAI id;
faster-whisper-server accepts it and serves `WHISPER_MODEL`.) The default image is
made on your machine at the first start from `Dockerfile.stt`: `fedirz/faster-whisper-server:latest-cpu`, pinned by
digest, with a current list of certificate authorities from pypi.org. That project no longer publishes, and its
successor, speaches, configures and loads models differently, so it is not a drop-in `WHISPER_IMAGE`.

After it finishes:

- **Dashboard:** `http://YOUR_IP:3001`. The container log prints a sign-in link; `docker exec vexa-lite vexa-signin-link`
  prints a new one
- **API:** `http://YOUR_IP:8056` (the gateway — auth, routing) · docs at `/docs`

To stop: `make -C meetings/shared/deploy/lite down` (data volumes are kept; `docker volume rm vexa-lite-pgdata
vexa-lite-storagedata` to wipe). After a MinIO upgrade, startup uses the new storage and leaves
`vexa-lite-miniodata` untouched. Old recordings do not play back until copied with the opt-in
`make -C meetings/shared/deploy/lite migrate-storage` ([upgrade guide](../../../../shared/docs/docs/upgrade-from-minio.mdx)).

## What's inside

Supervised by `supervisord`:

| Service | Port | Role |
|---|---|---|
| gateway | **8056** | the one front door — auth, scopes, routing, `/ws` fan-out |
| admin-api | 8001 | users + API keys + `/internal/validate` |
| meeting-api | 8080 | bots, transcripts, recordings (→ storage sidecar, S3) |
| runtime | 8090 | spawns bots as **child processes** (process backend) |
| mcp | 8010 (loopback) | the one assembled MCP server; the gateway relays `/mcp` to it |
| dashboard | **3001** | the web client (Next.js): bots, transcripts, recordings, keys, webhooks |
| redis | 6379 | bus + scheduler + streams (internal) |

External (the `make lite` sidecars): **PostgreSQL** (metadata) and **storage** — versitygw, an S3
server that keeps recordings as plain files in volume `vexa-lite-storagedata`.

### Architecture

```
+--------------------------------------------------------------+
|                    Vexa Lite container                       |
|                                                              |
|  gateway  admin-api  meeting-api  runtime                    |
|   :8056     :8001      :8080       :8090                      |
|                                                              |
|  mcp     dashboard   redis                                   |
|   :8010    :3001      :6379                                  |
|                                                              |
|  bot processes (Playwright, each with its own Xvfb + audio)  |
|     ← runtime spawns as child processes (process backend)    |
+--------------------------------------------------------------+
        |                    |                    |
        v                    v                    v
   Transcription        PostgreSQL        storage (versitygw)
     (external)         (sidecar)             (sidecar)
```

In [compose mode](../compose/README.md) the runtime spawns each bot in its **own
container** via the Docker socket; in lite they are child processes, each bot with its own uid, X
display (cookie only it holds) and audio daemon. There is no shared screen, so no VNC view.

Each bot's browser runs with Chromium's sandbox, and with none of the bot's own environment. The
sandbox is built on user namespaces, which Docker's default seccomp profile refuses, so `make up`
starts the container under
[`seccomp-userns.json`](../../../runtime/vexa_runtime/backends/process/seccomp-userns.json): Docker Engine
29.6.2's default profile ([moby/profiles](https://github.com/moby/profiles), Apache-2.0) with one
rule added, letting a process without `CAP_SYS_ADMIN` call `clone`/`unshare` for new namespaces and
`chroot` inside one. Only the bots keep that: every service starts through `bin/no-user-namespaces`,
and the runtime refuses it to every child but a
meeting bot. Started without the profile, the bots' browsers run unsandboxed and log why.

## Configuration

The repo-root `.env` (auto-seeded from `meetings/shared/deploy/compose/.env` if present, else minimal):

| Variable | Default | Description |
|---|---|---|
| `TRANSCRIPTION_SERVICE_URL` / `_TOKEN` | — | STT endpoint + key of the bot transcript pipeline. Unset → bots capture, no transcript |
| `TRANSCRIPTION_MODEL` | — | STT model id sent on every request — required by backends that validate it (Groq `whisper-large-v3-turbo`, vLLM's served name). Unset → `whisper-1` |
| `DEFAULT_TRANSCRIPTION_LANGUAGE` | — | The language bots transcribe in when neither the request nor the person says (e.g. `de`). See [Transcription language](https://docs.vexa.ai/how-to/transcription-language) |
| `DEFAULT_TRANSCRIPTION_ALLOWED_LANGUAGES` | — | Codes detection is restricted to, comma-separated, no spaces (e.g. `de,en`) |
| `MEETING_RETENTION_DAYS` | — | Erase a meeting's transcript, recordings and raw capture this many days after it ended. Unset → nothing is erased by age. See [Retention and legal hold](https://docs.vexa.ai/how-to/retention) |
| `SIGNAL_TAPE_MAX_AGE_DAYS` / `SIGNAL_TAPE_PROMOTED_MAX_AGE_DAYS` | — | Delete a raw copy, or one marked to be kept, this many days after it was stored. Unset → only the size budget deletes |
| `SIGNAL_TAPE_KEEP_DAYS` / `SIGNAL_TAPE_FAULT_DAYS` | — | For how many days the size budget deletes no raw copy, and for how many the copy of a call that ended with a fault is marked to be kept. Unset → the budget takes the oldest, and nothing is marked |
| `VEXA_CAPTURE_SIGNAL_NOTICE` | — | The sentence that tells a meeting about its raw copy. Set → only a recorded meeting whose notice is posted first is copied. See [Captured-signal tapes](https://docs.vexa.ai/configuration#captured-signal-tapes) |
| `VEXA_CAPTURE_SIGNAL_TERMS` | — | The version of your terms an account must have accepted before a raw copy of its meetings is kept. See [Captured-signal tapes](https://docs.vexa.ai/configuration#captured-signal-tapes). |
| `ADMIN_TOKEN` | minted per boot | admin API token (the stack's shared admin secret). It used to default to the published literal `changeme`; the entrypoint now mints a random one per boot when you set none, and admin-api/meeting-api refuse any published placeholder outright. Set it when something OUTSIDE the container has to present it. |
| `ADMIN_API_HOST` | `127.0.0.1` | where admin-api (`:8001`) listens. `0.0.0.0` lets another container on a private network create users and keys; plain HTTP, never publish it |
| `RUNTIME_WORKLOAD_UID_BASE` / `_SLOTS` | `1500000000` / `1000000` | the uids meeting bots run as. In a rootless container name a range it maps, e.g. `40000` / `20000` |
| `IMAGE_TAG` | `latest` | the `vexaai/vexa-lite` tag to pull (a local `vexa-lite:dev` build wins) |
| `DB_HOST` | set by `make up` | the database's host. There is no default: Lite holds no database inside it. `make up` passes its postgres sidecar's name; running the image yourself, pass your database's host; the entrypoint refuses to start without one. |
| `DB_PASSWORD` | minted by `make up` | the database password. There is no default: `make up` mints one into `.env` when it is unset or a published value (`postgres`), and sets it on the postgres sidecar on every run — so a volume created with the old `postgres` password moves to it without a separate step. Running the image yourself, pass your database's password; the entrypoint refuses to start without one. |
| `RUNTIME_API_TOKEN` | minted per boot | the runtime caller credential. Not exported to the container's programs: the entrypoint renders it into the environment of the runtime and meeting-api only (a root-only copy of the supervisor config at `/run/vexa/supervisord.conf`). `make test` checks that no other process holds it. |
| `RUNTIME_CALLBACK_SECRET` | a given `RUNTIME_API_TOKEN`, else minted per boot | what the runtime signs its events to meeting-api with; rendered into the environment of those two only |
| `MEETING_TOKEN_SECRET` | the given admin token, else minted | signs the token each bot carries. `make up` mints one of its own beside a new `ADMIN_TOKEN`. In the environment of meeting-api only |
| `BOT_REDIS_PASSWORD_SECRET` | the given admin token, else minted | each bot's own Redis password is derived from it; minted and held like the one above |
| `READ_LOG_ENABLED` | `false` | write down who read which meeting, transcript or recording. With `READ_LOG_STRICT`, `READ_LOG_KEEP_DAYS` and `READ_LOG_DATABASE_URL`: see [Read log](https://docs.vexa.ai/how-to/read-log) |

`make` variables (not `.env`) for the bundled local STT: `LOCAL_STT=1` (off by default),
`WHISPER_MODEL` (`Systran/faster-whisper-tiny.en`), `WHISPER_IMAGE`, `HOST_STT_PORT` (`8083`),
`HOST_STT_BIND` (`127.0.0.1`: the server has no login, so its port answers on this machine only; `0.0.0.0` opens it). When
`LOCAL_STT=1`, the bundled server overrides `TRANSCRIPTION_SERVICE_URL` for you.


An install that already has an admin token and no value for the last two keeps the values it ran with, so
its bots' tokens and passwords stay valid. Two keys may hold the same value.

## What is in this folder

- `bin/` — Programs the image ships
- `boot/` — The steps of the start, one file per subject
- `mk/` — Make targets for the image itself
- `tests/` — What the image and a running container must hold
- `Dockerfile.lite` — The image, stage by stage
- `Makefile` — Running the container: up, test, down
- `entrypoint.sh` — The order of the start; each step is in `boot/`
- `probe.sh` — Is it up? One whole journey through the gateway
- `keep-old-files.sh` — Copies the workspaces and the Redis store out of an older container before `up` or `down` removes it
- `storage-credentials.sh` — Mints the storage key pair into `.env`
- `supervisord.conf` — What runs inside: one program per service

## Debugging

```bash
docker logs -f vexa-lite                          # container logs
docker exec vexa-lite supervisorctl status        # all supervised services
docker exec vexa-lite supervisorctl restart meeting-api
docker exec vexa-lite ps aux | grep dist/index.js # running bot processes
```

## Lite vs. Compose

| | Lite | Compose |
|---|---|---|
| Bot isolation | a uid, display and audio daemon per bot | separate containers |
| Docker socket | not needed | required (runtime spawns over it) |
| Datastores | postgres + storage (versitygw) sidecars | in-stack |
| Setup | `make lite` | `make all` |

Outgrow lite? Switch to [compose](../compose/README.md) — same images, same contracts.

## Known limitations

| Issue | Note |
|---|---|
| Ephemeral redis | internal redis is in-container; mount `/var/lib/redis` for persistence |
| Identity keypair | generated on first boot into `$VEXA_LITE_STATE_DIR/identity` (default `/var/lib/vexa/state`; mount the `vexa-lite-state` volume to keep it across re-creating the container). Every Lite program runs as root in one container, so the private key is separated from the bots by its file mode, not by a process boundary |

## Smoke probe — "is this install actually working?"

```bash
make probe SURFACE=lite          # from the repo root, against a running `make lite`
```

The full-journey smoke (spawn → schedule → boot → join → transcribe → live-view → stop + a
one-shot log sweep of the container and every bot workload log), driven through the published
gateway. Lite runs the real bot, so the dead-URL journey's truthful terminal is a NAMED
failure — never a fake green. See `meetings/shared/deploy/lite/probe.sh`.
