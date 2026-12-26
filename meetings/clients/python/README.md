# vexa-slim — minimal gateway-only client

A small Python client that exercises the meetings control plane **through the gateway only** (`api.v1`).
It holds no redis URL and no domain internals.

## Levels (highest → lowest)

- **`vexa_slim/cookbook.py`** — composed operations that return data: `connect`, `whoami`,
  `bot_on_meeting`, `read_transcript`, `listen_to_meeting`.
- **`vexa_slim/scenarios.py`** — the live-transcript check (`run_transcript`) with a verdict and exit
  codes, driven by the CLI.
- **`vexa_slim/client.py`** — the SDK: `slim.meetings.*`.

```python
from vexa_slim import Slim, listen_to_meeting
from vexa_slim.config import api_key, gateway_url, load_env

load_env()
slim = Slim(gateway_url(), api_key())
segments = await listen_to_meeting(slim, "eee-ffff-ggg", seconds=20)
print(len(segments))
```

## Setup

```bash
pip install httpx
```

Config is read from the environment, falling back to `meetings/clients/python/.env.local` so it works
against a local stack out of the box:

- `GATEWAY_URL` (default `http://127.0.0.1:18056`)
- `VEXA_API_KEY` or `VEXA_BOT_API_KEY` — the gateway resolves this to a user and injects `X-User-Id`.

## Commands

```bash
python -m vexa_slim login --api-key KEY     # saves the key to .env.local
python -m vexa_slim whoami

# the live-transcript check: needs a bot already in the meeting, or --send-bot to put one there
python -m vexa_slim run abc-defg-hij --seconds 45
python -m vexa_slim run abc-defg-hij --send-bot https://meet.google.com/abc-defg-hij

python -m vexa_slim watch      abc-defg-hij --seconds 30
python -m vexa_slim transcript abc-defg-hij
python -m vexa_slim send-bot   abc-defg-hij --url https://meet.google.com/abc-defg-hij
python -m vexa_slim stop-bot   abc-defg-hij
```

Every meeting command takes `--platform` (default `google_meet`).

## Verdict (exit codes)

`run` prints a verdict and exits:

- `0` PASS — a transcript flowed.
- `2` setup error — no API key, or the gateway does not resolve it.
- `3` INCONCLUSIVE — no transcript flowed (bot not in the meeting, or a wrong `native_id`).
