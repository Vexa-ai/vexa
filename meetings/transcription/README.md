# transcription — the STT worker (faster-whisper, OpenAI-compatible)

The speech-to-text brick. A standalone FastAPI worker wrapping **faster-whisper / CTranslate2**
behind the OpenAI audio API (`POST /v1/audio/transcriptions`). The bot's whisper client
([`meetings/bot/modules/whisper`](../bot/modules/whisper)) streams audio windows here and gets
segments back; meeting-api's `collector` ingests those segments into `transcription_segments`
and fans them out. What the bot sends and reads back is the
[`transcription.v1`](../shared/contracts/transcription.v1) contract. Any OpenAI-audio-compatible client
works — it is not tied to Vexa.

## Why it is its own brick, deployed separately

GPU inference is expensive, stateful, and hardware-specific. Bundling it into the main
`make all` compose stack would force every self-host onto an NVIDIA GPU. So the GPU workload is
**carved out**: this brick ships its own deploy unit ([`meetings/transcription/deploy`](deploy))
that you stand up separately (GPU or CPU), and the main stack reaches it over the network via
`TRANSCRIPTION_SERVICE_URL` (base URL; the client appends `/v1/audio/transcriptions`).

It imports only third-party libraries, its own module and the shared library (`meetings/shared/library`).

## Surface

| Route | Purpose |
|---|---|
| `POST /v1/audio/transcriptions` | OpenAI Whisper-compatible transcription (multipart audio → verbose_json segments) |
| `POST /v1/audio/voices` | beta, off unless `VOICES_MODEL_DIR` names a Nemotron 3 Diarization folder: when each voice speaks in one microphone's sound, `{duration, voices, pieces: [{start, end, voice}]}`; what describes a voice stays in the call. Needs PyTorch and Transformers beside the service (not in this image: without them it answers `voices_failed`); a sound longer than `VOICES_LONGEST_S` (1800) is refused with 413 |
| `GET /health` | `200` when the model is loaded, `503` otherwise — the LB / compose healthcheck seam |
| `GET /` | service info (worker id · model · device) |

## Run

```bash
python -m vexa_transcription          # uvicorn worker on :8000 (needs API_TOKEN; loads MODEL_SIZE at the start)
uv run pytest -q                 # the autonomous contract suite (no GPU, no model download)
```

Container builds: `Dockerfile` (GPU, `nvidia/cuda` base) and `Dockerfile.cpu` (CPU-only).
Config (env): `MODEL_SIZE`, `DEVICE` (`cuda`/`cpu`), `COMPUTE_TYPE`, `API_TOKEN` (required: the service
does not start without it), `WARMUP` (`true` runs one
short inference before `/health` turns healthy, so the first request does not pay for it; off by default), plus the
decoding/VAD/backpressure knobs documented in the deploy unit's `.env.example`.
