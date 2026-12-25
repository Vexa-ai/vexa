# meetings/transcription/deploy — the STT service, deployed separately

The transcription service ([`meetings/transcription`](..))
is the **GPU workload, carved out** of the main stack. It is **not** part of `make all`: the main
`meetings/shared/deploy/compose` stack runs CPU-only anywhere, and reaches transcription over the network via
`TRANSCRIPTION_SERVICE_URL`. Stand this unit up wherever a GPU lives (the same host or a dedicated
GPU box).

## Why separate

GPU inference is expensive, stateful, and hardware-specific. Forcing it into `make all` would make
the quickstart require an NVIDIA GPU. Keeping it as its own deploy unit lets the core stack run
everywhere, and lets the GPU tier scale (add workers) and relocate independently.

## Run

No release publishes an image of this unit: compose builds it from this checkout under a local
name (`vexa/transcription`, `vexa/transcription-cpu`) and never pulls it.

```bash
cp .env.example .env          # set API_TOKEN (required), MODEL_SIZE, TRANSCRIPTION_LB_PORT
docker compose up -d --build  # GPU (nvidia-container-toolkit required)
# or, no GPU (set MODEL_SIZE=small or smaller in .env first):
docker compose -f docker-compose.cpu.yml up -d --build

docker compose logs -f        # wait for "Model loaded successfully"
curl http://localhost:8083/health
```

The nginx LB publishes port `8083` (`TRANSCRIPTION_LB_PORT`); it least-conn balances across
workers. Ships with one worker — scale out by uncommenting `transcription-worker-2/3` in
`docker-compose.yml` **and** `nginx.conf` (one GPU each).

### Several workers on one GPU

A worker answers `503` to a request beyond its `MAX_ACTIVE_REQUESTS` (20 on a GPU, 2 on a CPU). A bot that
gets a `503` keeps the audio and sends it again, so a busy worker shows up as a late live transcript. Text can
also be missing: a stopping bot waits at most 25 seconds for what is still owed, and what has no answer by then
is recorded as missing: `GET /transcripts/{platform}/{native_meeting_id}?include_gaps=true` lists it under `gaps`.
When the card has memory to spare (watch `nvidia-smi`: each worker loads its own copy of the model), start more
workers on it, then restart the load balancer, which looks its workers up only when it starts:

```bash
docker compose up -d --scale transcription-worker-1=4
docker compose restart transcription-api
```

Give the same `--scale` on every later `up`, or Compose goes back to one worker.

## Point the main stack at it

In the main stack's `meetings/shared/deploy/compose/.env`, set the **base URL** (the bot's whisper client appends
`/v1/audio/transcriptions`):

| Topology | `TRANSCRIPTION_SERVICE_URL` |
|---|---|
| Dedicated GPU host | `http://<gpu-host>:8083` |
| Same Docker host as the stack | `http://<host-LAN-ip>:8083` (or attach both to a shared external docker network and use `http://transcription-api`) |

The service does not start without `API_TOKEN`. Set the **same** value as `TRANSCRIPTION_SERVICE_TOKEN` in the main
stack's `.env`. Then bots transcribe end-to-end: bot → this service → segments → meeting-api
`collector` → `transcription_segments` → live fan-out.

**This unit ignores the request's `model` form part** (OpenAI-compat: the field is required, the
server decides): the model that actually runs is this unit's own `MODEL_SIZE`. So the main stack's
`TRANSCRIPTION_MODEL` has no effect here — it exists for backends that *validate* the model id
(Groq, vLLM, OpenAI-compatible gateways); leave it empty when pointing at this unit and pick the
model with `MODEL_SIZE` instead.

Downloaded model weights live in the `transcription-models` **named volume** (not the working
tree), persisted across restarts. Wipe with `docker volume rm transcription_transcription-models`.
