# tests

What the image and a running container must hold.

- `live/` — Runs inside a started container; `make test` runs three of them, `live/concurrent-bots.sh` the bots'
- `offline/` — Reads the image's files; no container and no Docker
